#!/usr/bin/env python3
"""Run on sail (needs the clones): what bundle code needs beyond npm, and how it checks it (Opdebeeck et al.,
SANER 2025, RQ1/RQ2 adapted to DSH), plus the Cordis services it uses and declares.

Population: out/population_ids.txt (common.population(): repos > 10 stars, one record per name). Files: the code
DSH loads, followed from the package entries through relative imports (experiment/RQ3/code_scan.reachable), read at
the collected commit.

Per bundle (out/outside.jsonl):
  programs        first argument of spawn / execFile / execa / cross-spawn, first word of exec / execSync (literals)
  env             process.env names read
  hosts           hosts of string-literal http(s) URLs (localhost / 127.0.0.1 kept apart as local services)
  platform, node_version   reads process.platform / process.version(s)
  checks          the check patterns found: guarded_import (require/import() inside try, or import().catch),
                  binary_lookup (which / command -v / where.exe / commandExists / lookpath), enoent (handles
                  ENOENT), env_check (if (!process.env.X)), env_default (process.env.X ?? / ||),
                  platform_branch (process.platform ===), node_version_check (process.versions.node / semver on
                  process.version), optional_service (ctx.get('x'))
  inject          services declared in `inject` (array / object form, ctx.inject([...]), static inject); object
                  form keeps required/optional
  services_used   ctx.<key> accesses that are not Cordis core properties (DSH vendor/cordis reflect.ts mixins)
  provides        services the bundle provides (ctx.provide / ctx.set / super(ctx, 'x') in a Service class)

    cd ~/dsh-plugin/2_extraction && ./run_sail.sh python3 -u ../experiment-v2/RQ2/scan_outside.py
"""

import csv
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

csv.field_size_limit(10**9)
HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(PROJECT / "experiment" / "RQ3"))
import code_scan  # noqa: E402

OUT = HERE / "out"
IDS = set((OUT / "population_ids.txt").read_text().split())

STR = r"""['"`]([^'"`\s]+)"""
PROGRAM = [re.compile(r"\b(?:spawn|spawnSync|execFile|execFileSync|execa|execaSync|crossSpawn|fork)\(\s*" + STR),
           re.compile(r"\b(?:exec|execSync|execaCommand|execaCommandSync)\(\s*['\"`]([\w./-]+)")]
ENV = re.compile(r"process\.env\.([A-Z_][A-Z0-9_]*)|process\.env\[\s*['\"]([A-Z_][A-Z0-9_]*)['\"]\s*\]")
URL = re.compile(r"""['"`]https?://([a-zA-Z0-9.-]+)""")
LOCAL = re.compile(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])$")
CHECKS = {
    "guarded_import": r"try\s*\{[^{}]{0,400}?(?:\brequire\(|\bimport\()|\bimport\([^)]{1,200}\)\s*\.catch\(",
    "binary_lookup": r"\bwhich\(|['\"]which['\"]|command\s+-v\b|where(?:\.exe)?\s|commandExists|lookpath|hasbin",
    "enoent": r"ENOENT",
    "env_check": r"if\s*\(\s*!\s*process\.env\.\w+",
    "env_default": r"process\.env\.\w+\s*(?:\?\?|\|\|)",
    "platform_branch": r"process\.platform\s*[!=]==?",
    "node_version_check": r"process\.versions?\.node|semver\.\w+\(\s*process\.version",
    "optional_service": r"\bctx\.get\(\s*['\"]",
}
CHECK = {k: re.compile(v) for k, v in CHECKS.items()}
INJECT = [re.compile(r"\binject\s*[:=]\s*(\[[^\]]{0,600}\]|\{[^{}]{0,600}(?:\{[^{}]{0,300}\}[^{}]{0,300})*\})"),
          re.compile(r"\bctx\.inject\(\s*(\[[^\]]{0,600}\])")]
NAME = re.compile(r"""['"]([\w.-]+)['"]|\b([A-Za-z_$][\w$]*)\s*:""")
CORE = {"reflect", "fiber", "registry", "events", "get", "set", "provide", "accessor", "mixin", "runtime", "effect",
        "inject", "plugin", "on", "once", "parallel", "emit", "serial", "bail", "waterfall", "root", "lifecycle",
        "isolate", "intercept", "extend", "name", "config", "scope", "store", "constructor", "then", "toJSON",
        "valueOf", "toString"}
CTXKEY = re.compile(r"\bctx\.([A-Za-z_$][\w$]*)")
PROVIDE = re.compile(r"\bctx\.(?:provide|set)\(\s*['\"]([\w.-]+)['\"]|super\(\s*ctx\s*,\s*['\"]([\w.-]+)['\"]")


def injected(text):
    """Services named in inject declarations: {name: 'required'|'optional'|'listed'}."""
    out = {}
    for rx in INJECT:
        for body in rx.findall(text):
            if body.startswith("["):
                for a, _ in NAME.findall(body):
                    if a:
                        out.setdefault(a, "listed")
            else:
                for part, kind in ((re.search(r"required\s*:\s*\[([^\]]*)\]", body), "required"),
                                   (re.search(r"optional\s*:\s*\[([^\]]*)\]", body), "optional")):
                    if part:
                        for a, _ in NAME.findall("[" + part.group(1) + "]"):
                            if a:
                                out[a] = kind
                if not re.search(r"required|optional", body):
                    for a, b in NAME.findall(body):
                        n = a or b
                        if n:
                            out.setdefault(n, "listed")
    return out


def scan(job):
    r, other_dirs = job
    d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
    listing = code_scan.git(r["repo"], "ls-tree", "-r", "--name-only", r["commit"], "--", d or ".").splitlines()
    files = [f for f in listing if code_scan.SRC.search(f) and not code_scan.NEVER.search(f[len(d):])
             and not any(f.startswith(o) for o in other_dirs)]
    used, how = code_scan.reachable(r, d, files)
    out = {"bundle_id": r["bundle_id"], "files_scanned": len(used), "scan_from": how}
    if not used:
        return out
    t = "\n".join(code_scan.git(r["repo"], "show", f"{r['commit']}:{f}")[:code_scan.MAX_BYTES] for f in used)
    progs = set()
    for rx in PROGRAM:
        progs |= {p.split("/")[-1] for p in rx.findall(t)}
    hosts = set(URL.findall(t))
    out.update({
        "programs": sorted(progs),
        "env": sorted({a or b for a, b in ENV.findall(t)}),
        "hosts": sorted(h for h in hosts if not LOCAL.match(h)),
        "local_urls": sorted(h for h in hosts if LOCAL.match(h)),
        "platform": "process.platform" in t,
        "node_version": bool(re.search(r"process\.versions?\b", t)),
        "checks": sorted(k for k, rx in CHECK.items() if rx.search(t)),
        "inject": injected(t),
        "services_used": sorted({k for k in CTXKEY.findall(t) if k not in CORE and not k.startswith("_")}),
        "provides": sorted({a or b for a, b in PROVIDE.findall(t)}),
    })
    return out


def main():
    rows = [r for r in csv.DictReader(open(PROJECT / "data" / "bundles.csv", encoding="utf-8")) if r["bundle_id"] in IDS]
    dirs = {}
    for r in csv.DictReader(open(PROJECT / "data" / "bundles.csv", encoding="utf-8")):
        dirs.setdefault(r["repo"], set()).add("" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/")
    jobs = []
    for r in rows:
        mine = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
        jobs.append((r, [o for o in dirs[r["repo"]] if o != mine and o.startswith(mine)]))
    print(f"{len(jobs)} bundles", flush=True)
    with open(OUT / "outside.jsonl", "w") as f, ThreadPoolExecutor(8) as pool:
        for i, x in enumerate(pool.map(scan, jobs), 1):
            f.write(json.dumps(x) + "\n")
            if i % 250 == 0:
                print(f"  {i}/{len(jobs)}", flush=True)
    print("wrote", OUT / "outside.jsonl", flush=True)


if __name__ == "__main__":
    main()
