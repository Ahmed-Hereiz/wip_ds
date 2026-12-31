"""Data collection (Zhang et al. 2026, Sec. 3.1-3.2, adapted to Discussions).

DSH's repository (deepseek-ai/deepseek-harness) has Issues disabled, so users report bugs in Discussions. As the
equivalent of Zhang et al.'s closed issues, we keep the discussions closed as Resolved or with an accepted answer,
in the categories where users report problems, and drop those closed as Duplicate/Outdated (Zhang et al. remove
duplicates and deprecated issues). The bug filter itself is done in the coding step.

Input: experiment/discussions/out/discussions.jsonl (all discussions, collected 2026-10-30) and
experiment/discussions/out/closed_state_reason.json (stateReason of every closed discussion).
Output: coding/threads.jsonl (each thread in full: body, selected answer, up to 100 comments with 30 replies each),
out/funnel.txt (the counts of each step).
"""

import collections as C
import json
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).parent
SRC = HERE.parents[2] / "experiment" / "discussions" / "out"
OUT = HERE / "coding" / "threads.jsonl"
CATS = {"General", "Ideas", "Q&A"}
Q = """query($n:Int!){repository(owner:"deepseek-ai",name:"deepseek-harness"){discussion(number:$n){number url title body
createdAt closed closedAt stateReason category{name} author{login} authorAssociation isAnswered
answer{author{login} authorAssociation body}
comments(first:100){totalCount nodes{author{login} authorAssociation body createdAt isAnswer
replies(first:30){nodes{author{login} authorAssociation body createdAt}}}}}}}"""

D = [json.loads(l) for l in open(SRC / "discussions.jsonl")]
R = {int(k): v for k, v in json.load(open(SRC / "closed_state_reason.json")).items()}
s1 = [d for d in D if d["category"]["name"] in CATS]
s2 = [d for d in s1 if d["closed"] or d["isAnswered"]]
s3 = [d for d in s2 if R.get(d["number"]) not in ("OUTDATED", "DUPLICATE") and (R.get(d["number"]) == "RESOLVED" or d["isAnswered"])]
dropped = C.Counter(R.get(d["number"]) for d in s2 if d not in s3)
dates = sorted(d["createdAt"][:10] for d in D)
f = [f"0 all discussions ({dates[0]} .. {dates[-1]}): {len(D):,}",
     f"1 General / Q&A / Ideas: {len(s1):,} (removed {len(D) - len(s1):,}: "
     + ", ".join(f"{k} {v}" for k, v in C.Counter(d['category']['name'] for d in D if d not in s1).most_common()) + ")",
     f"2 closed or answered: {len(s2):,} (removed {len(s1) - len(s2):,} open and unanswered)",
     f"3 closed as Resolved or answered: {len(s3):,} (removed {len(s2) - len(s3)}: "
     + ", ".join(f"{k} {v}" for k, v in dropped.most_common()) + ")",
     "  by category: " + ", ".join(f"{k} {v}" for k, v in C.Counter(d['category']['name'] for d in s3).most_common()),
     f"  resolved only {sum(1 for d in s3 if not d['isAnswered'])}, answered only {sum(1 for d in s3 if not d['closed'])}, "
     f"both {sum(1 for d in s3 if d['isAnswered'] and d['closed'])}"]
(HERE / "out" / "funnel.txt").write_text("\n".join(f) + "\n")
print("\n".join(f))

done = {json.loads(l)["number"] for l in open(OUT)} if OUT.exists() else set()
with open(OUT, "a") as fo:
    for d in s3:
        if d["number"] in done:
            continue
        for i in range(5):
            r = subprocess.run(["gh", "api", "graphql", "-f", f"query={Q}", "-F", f"n={d['number']}"], capture_output=True, text=True)
            try:
                t = json.loads(r.stdout)["data"]["repository"]["discussion"]
                break
            except Exception:
                time.sleep(5 * (i + 1))
        else:
            print("failed", d["number"])
            continue
        fo.write(json.dumps(t, ensure_ascii=False) + "\n")
        fo.flush()
print(sum(1 for _ in open(OUT)), "threads ->", OUT)
