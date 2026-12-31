"""Fetch the creation dates of the GitHub issues (not PRs) of third-party bundle repositories, for f1_growth (d).

Repositories: common.population() repos created on or after DSH's first commit (repos dedicated to DSH plugins;
older general-purpose projects that also ship a bundle are left out), minus the repos carrying DSH's history.
Uses `gh api graphql` (the caller's gh login). Output: data/issues.jsonl, one line per repo (resumable).
"""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import DSH_FIRST_COMMIT, excluded_repos, population, when

OUT = Path(__file__).resolve().parent / "data" / "issues.jsonl"
Q = """query($o:String!,$n:String!,$c:String){repository(owner:$o,name:$n){issues(first:100,after:$c){
pageInfo{hasNextPage endCursor} nodes{number createdAt author{login}}}}}"""


def fetch(repo):
    o, n = repo.split("/")
    issues, cursor = [], None
    while True:
        args = ["gh", "api", "graphql", "-f", f"query={Q}", "-f", f"o={o}", "-f", f"n={n}"] + \
               (["-f", f"c={cursor}"] if cursor else [])
        for _ in range(3):
            p = subprocess.run(args, capture_output=True, text=True)
            if p.returncode == 0:
                break
        else:
            return {"repo": repo, "error": p.stderr[-300:], "issues": issues}
        r = json.loads(p.stdout)["data"]["repository"]
        if not r:
            return {"repo": repo, "error": "not found", "issues": issues}
        page = r["issues"]
        issues += [{"number": i["number"], "createdAt": i["createdAt"],
                    "author": (i["author"] or {}).get("login")} for i in page["nodes"]]
        if not page["pageInfo"]["hasNextPage"]:
            return {"repo": repo, "issues": issues}
        cursor = page["pageInfo"]["endCursor"]


P, ex = population(), excluded_repos()
repos = sorted({r["repo"] for r in P.values() if r["repo_created_at"] and when(r["repo_created_at"]) >= DSH_FIRST_COMMIT
                and r["repo"] not in ex})
done = {json.loads(l)["repo"] for l in open(OUT)} if OUT.exists() else set()
todo = [r for r in repos if r not in done]
print(f"repos {len(repos)} | done {len(done)} | todo {len(todo)}", flush=True)
with open(OUT, "a") as f, ThreadPoolExecutor(4) as ex_:
    for k, res in enumerate(ex_.map(fetch, todo), 1):
        f.write(json.dumps(res) + "\n"); f.flush()
        if k % 100 == 0:
            print(k, flush=True)
print("finished", flush=True)
