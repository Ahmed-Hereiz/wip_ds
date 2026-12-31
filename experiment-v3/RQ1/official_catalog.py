"""What DSH offers to plugins at the end of our collection: its services and its events.

Source: two catalogs that DSH generates from its own code (scripts/gen-doc-graphs.ts), read at the last commit of
deepseek-ai/deepseek-harness on or before the end of collection (common.END):
  docs/capability-seams.md         one row per service: ctx key, role (core / seam / service / bundle), owner
                                   package, implementation packages, direct consumers
  packages/bundle/{base,web-app}/cordis.patch.yml   the rows DSH itself ships (id -> package), base first
  docs/event-producer-consumer.md  one row per event: name, dispatch mode (emit / serial / waterfall / bail /
                                   parallel), dispatching packages, listening packages
Output: data/official_services.csv, data/official_events.csv, data/official_rows.csv, data/official_catalog.txt (commit, date, counts).
Package names: a catalog name `x` is the npm package `@deepseek-ai/dsh-x` (checked against the release).
Needs `gh` (authenticated); run once.
"""

import csv
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import END  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "experiment" / "RQ3"))
import rq3  # noqa: E402  (patch parser shared with v1/v2)

REPO = "deepseek-ai/deepseek-harness"
DATA = Path(__file__).resolve().parent / "data"


def gh(path, raw=False):
    cmd = ["gh", "api", path] + (["-H", "Accept: application/vnd.github.raw"] if raw else [])
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


until = END.strftime("%Y-%m-%dT23:59:59Z")
c = json.loads(gh(f"repos/{REPO}/commits?sha=master&until={until}&per_page=1"))[0]
sha, date = c["sha"], c["commit"]["committer"]["date"]
version = json.loads(gh(f"repos/{REPO}/contents/packages/core/tools/package.json?ref={sha}", raw=True))["version"]

link = re.compile(r"\[`([^`]+)`\]\([^)]*\)|`([^`]+)`")
names = lambda cell: [a or b for a, b in link.findall(cell)]

# ---------------------------------------------------------------- services
seams = gh(f"repos/{REPO}/contents/docs/capability-seams.md?ref={sha}", raw=True)
S = []
for line in seams.splitlines():
    m = re.match(r"\| `ctx\.(\w+)` \| `(\w+)` \|(.*)\|\s*$", line)
    if not m:
        continue
    cells = [x.strip() for x in m.group(3).split(" | ")]
    owner, impls, consumers = (names(cells[i]) if i < len(cells) else [] for i in range(3))
    S.append({"service": m.group(1), "role": m.group(2), "owner": ";".join(owner), "implementations": ";".join(impls),
              "consumers": ";".join(consumers)})

# ---------------------------------------------------------------- events
evdoc = gh(f"repos/{REPO}/contents/docs/event-producer-consumer.md?ref={sha}", raw=True)
E, seen = [], set()
for line in evdoc.splitlines():
    m = re.match(r"\| `([^`]+)` \| `(\w+)` \| (.*?) \| (.*?) \| (.*?) \|\s*$", line)
    if not m or m.group(1) in seen:
        continue
    seen.add(m.group(1))
    E.append({"event": m.group(1), "mode": m.group(2), "dispatchers": ";".join(names(re.sub(r"\(`[^`]*`\)", "", m.group(4)))),
              "listeners": ";".join(names(m.group(5)))})

# ---------------------------------------------------------------- rows DSH ships (web profile: base, then web-app)
R = {}
for layer in ("base", "web-app"):
    text = gh(f"repos/{REPO}/contents/packages/bundle/{layer}/cordis.patch.yml?ref={sha}", raw=True)
    for op in rq3.parse(text):
        if not isinstance(op, dict):
            continue
        rows = op.get("insert") if isinstance(op.get("insert"), list) else []
        for e, parent, via in rq3.walk(rows):
            if via != "preset" and e.get("id") and e.get("name"):
                R.setdefault(str(e["id"]), {"id": str(e["id"]), "package": str(e["name"]), "layer": layer,
                                            "group": parent, "disabled": str(e.get("disabled") is True)})
        if op.get("id") and str(op["id"]) in R and "disabled" in op:
            R[str(op["id"])]["disabled"] = str(op["disabled"] is True)
R = list(R.values())

for name, rows in (("official_services.csv", S), ("official_events.csv", E), ("official_rows.csv", R)):
    with open(DATA / name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

roles = {}
for r in S:
    roles[r["role"]] = roles.get(r["role"], 0) + 1
modes = {}
for r in E:
    modes[r["mode"]] = modes.get(r["mode"], 0) + 1
lines = [f"commit {sha} ({date}), DSH version {version}",
         f"services {len(S)}: " + ", ".join(f"{k} {v}" for k, v in sorted(roles.items(), key=lambda kv: -kv[1])),
         f"rows shipped (base + web-app) {len(R)}, off by default {sum(r['disabled'] == 'True' for r in R)}",
         f"events {len(E)}: " + ", ".join(f"{k} {v}" for k, v in sorted(modes.items(), key=lambda kv: -kv[1]))]
(DATA / "official_catalog.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
