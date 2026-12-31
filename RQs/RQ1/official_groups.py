"""DSH's own grouping of the rows it ships: the package group each row's package lives in (packages/<group>/...).

Source: every installed DeepSeek package declares its source folder in package.json `repository.directory` (DSH
0.2.1-rc.2 in ~/dsh-sandbox, one release candidate before the end-of-collection commit); the group is the folder
under packages/, as listed and described in DSH's packages/README.md ("grouped by capability family").
Rows of DSH's composed web profile (dsh_web_default_config.yml) that are not in base/web-app are mapped the same way.
Output: data/official_row_groups.json (row id -> group). One row whose package is not installed in the sandbox
(ui-entry-customization) is assigned by its name prefix (client, like every other ui-* row)."""

import contextlib
import csv
import glob
import io
import sys
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
d = {}
for f in glob.glob(os.path.expanduser("~/dsh-sandbox/app/node_modules/@deepseek-ai/*/package.json")):
    j = json.load(open(f))
    d[j["name"]] = j["repository"]["directory"]
G = {}
for r in csv.DictReader(open(HERE / "data" / "official_rows.csv")):
    base = "/".join(r["package"].split("/")[:2])
    if base in d:
        G[r["id"]] = d[base].split("/")[1] if d[base].startswith("packages/") else d[base]
# rows of DSH's composed web profile beyond base + web-app (preset rows, rows DSH ships off, ...): same mapping
sys.path.insert(0, str(HERE.parent / "RQ2"))
with contextlib.redirect_stdout(io.StringIO()):
    import conflicts as K
for e, _, via in K.rq3.walk(K.rq3.parse((HERE.parent / "RQ2" / "data" / "dsh_web_default_config.yml").read_text())):
    if isinstance(e, dict) and e.get("id") and e.get("name") and str(e["id"]) not in G:
        base = "/".join(str(e["name"]).split("/")[:2])
        if base in d:
            G[str(e["id"])] = d[base].split("/")[1] if d[base].startswith("packages/") else d[base]
G.setdefault("ui-entry-customization", "client")
G.setdefault("entry-customization", "client")   # a group row of client UI entries (ui-entry-customization)
missing = sorted(i for i in K.DSH_ROWS if i not in G)
print("DSH rows without a group:", missing)
json.dump(G, open(HERE / "data" / "official_row_groups.json", "w"), indent=1)
print(len(G), "rows mapped")
