"""Random sample for labelling: closed external issues created between DSH's public release and the end of our
Discussions collection (2026-08-13 .. 2026-10-25, same window as the Discussions part). Sample size for a 95% confidence
level and 5% margin of error (Cochran, p = 0.5): 385; the finite-population correction would give fewer, so 385 is
conservative. Stratified by repository in proportion to its issues (largest remainder), so each repo keeps its share.
Output: coding/sample.jsonl, coding/in_XX.jsonl (10 batches, compact text), out/funnel.txt (appended)."""

import collections as C
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
END, n = "2026-10-25", 385
I = [i for i in map(json.loads, open(HERE / "coding" / "issues.jsonl")) if i["createdAt"][:10] <= END]
by = C.defaultdict(list)
for i in I:
    by[i["repo"]].append(i)
q = {r: n * len(v) / len(I) for r, v in by.items()}
k = {r: int(x) for r, x in q.items()}
for r in sorted(q, key=lambda r: -(q[r] - k[r]))[: n - sum(k.values())]:
    k[r] += 1
random.seed(2026)
S = [i for r in sorted(by) for i in random.sample(sorted(by[r], key=lambda i: i["number"]), k[r])]
cut = lambda s, m: (s or "") if len(s or "") <= m else (s or "")[:m] + " [...]"
who = lambda x: f"{(x.get('author') or {}).get('login', 'ghost')} ({x.get('authorAssociation', '')})"
with open(HERE / "coding" / "sample.jsonl", "w") as f:
    for i in S:
        f.write(json.dumps(i, ensure_ascii=False) + "\n")
random.shuffle(S)
for b in range(10):
    with open(HERE / "coding" / f"in_{b:02d}.jsonl", "w") as f:
        for i in S[b::10]:
            p = [f"{i['repo']}#{i['number']} closed={i['stateReason']} labels={[l['name'] for l in i['labels']['nodes']]} "
                 f"closing_PRs={[x['number'] for x in i['closedByPullRequestsReferences']['nodes']]}",
                 f"TITLE: {i['title']}", f"AUTHOR: {who(i)}", "BODY:", cut(i["body"], 8000)]
            p += [f"--- COMMENT by {who(c)}:\n{cut(c['body'], 3000)}" for c in i["comments"]["nodes"]]
            f.write(json.dumps({"id": f"{i['repo']}#{i['number']}", "text": cut("\n".join(p), 30000)}, ensure_ascii=False) + "\n")
L = [f"  within the Discussions window (created <= {END}): {len(I):,}",
     f"  random sample (95% confidence, 5% margin), stratified by repo: {len(S)}: " +
     ", ".join(f"{r.split('/')[1]} {k[r]}/{len(by[r])}" for r in sorted(by, key=lambda r: -len(by[r])))]
with open(HERE / "out" / "funnel.txt", "a") as f:
    f.write("\n".join(L) + "\n")
print("\n".join(L))
