"""DSH's services in every release: the service names DSH's own code provides (super(ctx, 'x') / .provide('x')) at each
release tag up to the end of collection, read from a full clone of deepseek-ai/deepseek-harness (~/dsh-src/
deepseek-harness-full; `git grep` over packages/ and apps/ TypeScript at each tag). A name present in some release
but not at the end-of-collection commit is a service DSH removed.
Output: data/official_services_history.tsv (release, date, service), data/official_services_lifetime.csv
(service, first release date, last release date, current)."""

import csv
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "dsh-src" / "deepseek-harness-full"
END_COMMIT, END = "d02ea370ee15556a643207eeb21810c29ca8c437", "2026-10-25"
PAT = r"""super\(\s*ctx\s*,\s*['"][A-Za-z0-9_]+['"]|\.provide\(\s*['"][A-Za-z0-9_]+['"]"""
git = lambda *a: subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True).stdout
rows = []
for t in git("tag", "-l", "dsh-v*", "--sort=creatordate").split() + [END_COMMIT]:
    d = git("log", "-1", "--format=%cs", t).strip()
    if d > END:
        continue
    out = git("grep", "-hoE", PAT, t, "--", "packages/*.ts", "packages/*.tsx", "apps/*.ts", "apps/*.tsx")
    for s in sorted(set(re.findall(r"""['"]([A-Za-z0-9_]+)['"]""", out))):
        rows.append((t, d, s))
with open(HERE / "data" / "official_services_history.tsv", "w") as f:
    f.writelines("\t".join(r) + "\n" for r in rows)
first, last = {}, {}
for t, d, s in rows:
    first.setdefault(s, d)
    last[s] = max(last.get(s, ""), d)
cur = {s for t, d, s in rows if t == END_COMMIT}
with open(HERE / "data" / "official_services_lifetime.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["service", "first", "last", "current"])
    for s in sorted(first):
        w.writerow([s, first[s], last[s], s in cur])
print(len(first), "services ever,", len(cur), "current,", len(first) - len(cur), "removed")
