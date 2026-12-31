"""Split coding/threads.jsonl into 10 batches (coding/in_XX.jsonl) for the coders, in a compact form: one text per
thread with the body, the accepted answer and every comment/reply, each tagged with its author's association.
Long posts are cut (body 8,000 chars, comment 3,000, thread 30,000) so a batch fits one coder."""

import json
from pathlib import Path

HERE = Path(__file__).parent / "coding"
T = [json.loads(l) for l in open(HERE / "threads.jsonl")]
cut = lambda s, n: (s or "") if len(s or "") <= n else (s or "")[:n] + " [...]"
who = lambda x: f"{(x.get('author') or {}).get('login', 'ghost')} ({x.get('authorAssociation', '')})"


def compact(t):
    parts = [f"#{t['number']} [{t['category']['name']}] closed={t['stateReason']} answered={t['isAnswered']}",
             f"TITLE: {t['title']}", f"AUTHOR: {who(t)}", "BODY:", cut(t["body"], 8000)]
    for c in t["comments"]["nodes"]:
        parts.append(f"--- COMMENT by {who(c)}{' [ACCEPTED ANSWER]' if c.get('isAnswer') else ''}:\n{cut(c['body'], 3000)}")
        for r in c["replies"]["nodes"]:
            parts.append(f"    --- reply by {who(r)}:\n    {cut(r['body'], 3000)}")
    return {"number": t["number"], "text": cut("\n".join(parts), 30000)}


B = 10
for i in range(B):
    with open(HERE / f"in_{i:02d}.jsonl", "w") as f:
        for t in T[i::B]:
            f.write(json.dumps(compact(t), ensure_ascii=False) + "\n")
print([sum(len(l) for l in open(HERE / f"in_{i:02d}.jsonl")) for i in range(B)])
