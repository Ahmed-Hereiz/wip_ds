"""Data collection for RQ3 (second half): closed issues of the top 10 third-party plugin repositories.

Repositories: the 10 most-downloaded repositories on npm (package downloads assigned to the repository each package
declares, else its most-starred copy) among the RQ1 population (> 10 stars) with >= 50 closed issues.
Like Zhang et al. (2026) we take closed issues (not PRs); we keep those created from DSH's public release
(2026-08-13), opened by external users (not a bot, not the repository owner, not OWNER/MEMBER/COLLABORATOR), and
drop those closed as duplicate (Zhang et al. remove duplicates). The bug filter is done in the coding step.
Output: coding/issues.jsonl (every kept issue with its comments), out/funnel.txt.
"""

import collections as C
import json
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).parent
REPOS = ["zhu1090093659/dsh-web", "ranxianglei/billion-context", "dsh-market/dsh-market", "omdsh-dev/DSH-better-sidebar",
         "liustack/modlens", "bowenliang123/dsh-context", "MichengAI/dsh-codex-ui", "MeteorNOX/DeepSeek-Balance-Whale-Widget",
         "MichengAI/dsh-skills-manager", "omdsh-dev/dsh-mnemon"]
START = "2026-08-13"
Q = """query($o:String!,$n:String!,$c:String){repository(owner:$o,name:$n){issues(states:CLOSED,first:40,after:$c,
orderBy:{field:CREATED_AT,direction:DESC}){pageInfo{hasNextPage endCursor} nodes{number url title body createdAt closedAt
stateReason author{login __typename} authorAssociation labels(first:10){nodes{name}}
closedByPullRequestsReferences(first:3){nodes{number}}
comments(first:40){totalCount nodes{author{login __typename} authorAssociation body createdAt}}}}}}"""


def gql(o, n, c):
    for i in range(6):
        a = ["gh", "api", "graphql", "-f", f"query={Q}", "-F", f"o={o}", "-F", f"n={n}"] + (["-F", f"c={c}"] if c else [])
        r = subprocess.run(a, capture_output=True, text=True)
        try:
            return json.loads(r.stdout)["data"]["repository"]["issues"]
        except Exception:
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"{o}/{n}: {r.stderr[:300]}")


cnt = C.defaultdict(C.Counter)
with open(HERE / "coding" / "issues.jsonl", "w") as f:
    for repo in REPOS:
        o, n = repo.split("/")
        cur, done = None, False
        while not done:
            page = gql(o, n, cur)
            for it in page["nodes"]:
                if it["createdAt"][:10] < START:
                    done = True
                    break
                a = it["author"] or {}
                c = cnt[repo]
                c["closed"] += 1
                if a.get("__typename") == "Bot" or "bot" in (a.get("login") or "").lower():
                    c["bot"] += 1
                elif a.get("login", "").lower() == o.lower() or it["authorAssociation"] in ("OWNER", "MEMBER", "COLLABORATOR"):
                    c["self"] += 1
                elif it["stateReason"] == "DUPLICATE":
                    c["duplicate"] += 1
                else:
                    c["kept"] += 1
                    f.write(json.dumps(dict(it, repo=repo), ensure_ascii=False) + "\n")
            cur = page["pageInfo"]["endCursor"]
            done = done or not page["pageInfo"]["hasNextPage"]
        print(repo, dict(cnt[repo]), flush=True)
T = C.Counter()
for c in cnt.values():
    T.update(c)
L = [f"closed issues created since {START} in the top 10 repos: {T['closed']:,}",
     f"  removed: bot {T['bot']}, owner/maintainer {T['self']}, closed as duplicate {T['duplicate']}",
     f"  kept (external, not duplicate): {T['kept']:,}"] + [f"    {r}: {dict(cnt[r])}" for r in REPOS]
(HERE / "out" / "funnel.txt").write_text("\n".join(L) + "\n")
print("\n".join(L))
