"""Release histories from registry.npmjs.org -> data/npm_registry.jsonl (one compact line per package).

  phase 1  every third-party bundle on npm (npm.csv: on npm, dsh.bundle in at least one version):
           per version its publish time, whether it declares dsh.bundle, and its run-time ranges
           (dependencies + peerDependencies; a name in both keeps the peer range)
  phase 2  every package those versions depend on (official @deepseek-ai/*, other bundles, npm
           libraries): per version its publish time

Resumes: packages already in the file are skipped. 8 requests at a time; the registry is not the
rate-limited downloads API.
"""

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import DATA, load

FILE = DATA / "npm_registry.jsonl"
S = requests.Session()
S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))
LOCK = threading.Lock()


def fetch(name):
    for attempt in range(8):
        try:
            r = S.get("https://registry.npmjs.org/" + quote(name, safe="@"), timeout=120)
        except requests.RequestException:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return None
        time.sleep(int(r.headers.get("Retry-After") or 0) or 5 * 2 ** attempt)
    raise RuntimeError(f"{r.status_code} for {name}")


def compact(name, doc, with_deps):
    if doc is None:
        return {"name": name, "missing": True}
    t = doc.get("time") or {}
    out = {"name": name, "dist_tags": doc.get("dist-tags") or {}, "versions": {}}
    for v, m in (doc.get("versions") or {}).items():
        rec = {"time": t.get(v)}
        if m.get("deprecated"):
            rec["deprecated"] = True
        if with_deps:
            deps = {}
            for field in ("dependencies", "peerDependencies"):   # peer last: it wins
                if isinstance(m.get(field), dict):
                    deps.update({k: str(r) for k, r in m[field].items()})
            rec["deps"] = deps
            rec["bundle"] = isinstance((m.get("dsh") or {}).get("bundle"), dict) if isinstance(m.get("dsh"), dict) else False
        out["versions"][v] = rec
    return out


done = {}
if FILE.exists():
    for line in open(FILE):
        d = json.loads(line)
        done[d["name"]] = d
out = open(FILE, "a")


def run(names, with_deps, label):
    todo = [n for n in names if n not in done]
    print(f"{label}: {len(names):,} packages, {len(todo):,} to fetch", flush=True)

    def one(n):
        rec = compact(n, fetch(n), with_deps)
        with LOCK:
            done[n] = rec
            out.write(json.dumps(rec, separators=(",", ":")) + "\n")
            out.flush()
        return n

    with ThreadPoolExecutor(8) as ex:
        for i, _ in enumerate(ex.map(one, todo), 1):
            if i % 200 == 0 or i == len(todo):
                print(f"  {label} {i:,}/{len(todo):,}", flush=True)


bundles = [r["name"] for r in load("npm.csv") if r["npm_status"] == "on_npm" and int(r["versions_with_dsh_bundle"] or 0) > 0]
run(bundles, True, "phase 1 bundles")

targets = sorted({k for n in bundles if not done[n].get("missing")
                  for v in done[n]["versions"].values() if v.get("bundle") for k in v.get("deps", {})})
run([t for t in targets if t not in set(bundles)], False, "phase 2 dependency targets")
print("wrote", FILE, len(done), "packages")
