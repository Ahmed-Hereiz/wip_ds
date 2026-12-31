#!/usr/bin/env python3
"""Builder 4 -- the files of every bundle at the collected commit (runs on sail; read-only `git ls-tree`).

  out/files.jsonl   bundle_id, files: [path relative to the bundle dir]  -- node_modules, .git and the
                    directories of other bundles of the same repo left out

Used by the composition findings (what a bundle is made of), the DSH counterpart of the component
analysis in the Claude Code plugin study (wip-software_for_agents/3_rq1).
    cd ~/dsh-plugin/2_extraction && ./run_sail.sh python3 -u ../RQs/lib/b4_files.py
"""

import collections
import csv
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

csv.field_size_limit(10**9)
HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
CLONES = Path(os.getenv("DSH_CLONES", Path.home() / "dsh_clones"))
SKIP = re.compile(r"(^|/)(node_modules|\.git)(/|$)")


def one(job):
    r, others = job
    d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
    out = subprocess.run(["git", "-C", str(CLONES / r["repo"].replace("/", "__")), "ls-tree", "-r", "--name-only",
                          r["commit"], "--", d or "."], capture_output=True, text=True, errors="replace").stdout
    files = [f[len(d):] for f in out.splitlines()
             if not SKIP.search(f) and not any(f.startswith(o) for o in others)]
    return {"bundle_id": r["bundle_id"], "files": files}


def main():
    rows = [r for r in csv.DictReader(open(PROJECT / "data" / "bundles.csv", encoding="utf-8"))
            if r["path_kind"] != "fixture_or_example"]
    ok = {c["repo"] for c in csv.DictReader(open(PROJECT / "data" / "clones.csv")) if c["clone_status"] == "ok"}
    rows = [r for r in rows if r["repo"] in ok]
    dirs = collections.defaultdict(set)
    for r in rows:
        dirs[r["repo"]].add("" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/")
    jobs = []
    for r in rows:
        mine = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
        jobs.append((r, [o for o in dirs[r["repo"]] if o != mine and o.startswith(mine)]))
    with ThreadPoolExecutor(8) as pool, open(HERE / "out" / "files.jsonl", "w", encoding="utf-8") as f:
        for i, x in enumerate(pool.map(one, jobs), 1):
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
            if i % 500 == 0:
                print(f"  {i}/{len(jobs)}", flush=True)
    print("wrote", HERE / "out" / "files.jsonl")


if __name__ == "__main__":
    main()
