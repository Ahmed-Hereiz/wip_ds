#!/usr/bin/env python3
"""Builder 2 -- one snapshot per bundle, read from the clone at the collected commit (runs on sail).

  out/snapshot.jsonl   bundle_id, repo, dir, commit, commit_date, manifest (package.json),
                       patches {file: text} (every file in dsh.bundle.patch), readme (first 4,000 chars,
                       the bundle dir's README, else the repo root's)

Reading the patch from the clone also recovers the bundles whose raw download failed in stage 1.
Read-only (`git show`). Run inside the extraction image:
    cd ~/dsh-plugin/2_extraction && ./run_sail.sh python3 -u ../RQs/lib/b2_snapshot.py
"""

import csv
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

csv.field_size_limit(10**9)
HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
CLONES = Path(os.getenv("DSH_CLONES", Path.home() / "dsh_clones"))
(HERE / "out").mkdir(exist_ok=True)


def git(repo, *a):
    return subprocess.run(["git", "-C", str(CLONES / repo.replace("/", "__")), *a],
                          capture_output=True, text=True, errors="replace").stdout


def one(r):
    d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
    c = r["commit"]
    out = {"bundle_id": r["bundle_id"], "repo": r["repo"], "dir": r["dir"], "commit": c,
           "commit_date": git(r["repo"], "log", "-1", "--format=%cI", c).strip()}
    try:
        man = json.loads(git(r["repo"], "show", f"{c}:{d}package.json"))
    except ValueError:
        man = {}
    out["manifest"] = man
    patch = ((man.get("dsh") or {}).get("bundle") or {}).get("patch") if isinstance(man.get("dsh"), dict) else None
    files = [patch] if isinstance(patch, str) else [p for p in (patch or []) if isinstance(p, str)]
    out["patches"] = {}
    for f in files:
        p = os.path.normpath(d + f.lstrip("./")) if not f.startswith("/") else f.lstrip("/")
        out["patches"][f] = git(r["repo"], "show", f"{c}:{p}")
    listing = git(r["repo"], "ls-tree", "--name-only", c, d or ".").split("\n")
    readme = next((x for x in listing if os.path.basename(x).lower() in ("readme.md", "readme.en.md", "readme")), None)
    if not readme and d:
        readme = next((x for x in git(r["repo"], "ls-tree", "--name-only", c).split("\n")
                       if x.lower() in ("readme.md", "readme.en.md", "readme")), None)
    out["readme"] = git(r["repo"], "show", f"{c}:{readme}")[:4000] if readme else ""
    return out


def main():
    rows = [r for r in csv.DictReader(open(PROJECT / "data" / "bundles.csv", encoding="utf-8"))
            if r["path_kind"] != "fixture_or_example"]
    ok = {c["repo"] for c in csv.DictReader(open(PROJECT / "data" / "clones.csv")) if c["clone_status"] == "ok"}
    rows = [r for r in rows if r["repo"] in ok]
    print(len(rows), "bundles", flush=True)
    with ThreadPoolExecutor(8) as pool, open(HERE / "out" / "snapshot.jsonl", "w", encoding="utf-8") as f:
        for i, s in enumerate(pool.map(one, rows), 1):
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
            if i % 500 == 0:
                print(f"  {i}/{len(rows)}", flush=True)
    print("wrote", HERE / "out" / "snapshot.jsonl")


if __name__ == "__main__":
    main()
