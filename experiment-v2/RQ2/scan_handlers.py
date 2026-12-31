"""Run on sail (needs the clones): the code of the listeners bundles register on the agent loop, to see what they do.

Population: out/population_ids.txt. Same file ownership as scan_events.py (tracked code under the bundle dir,
nested package.json dirs excluded, tests skipped). For every `<x>.on('<event>', handler)` / serial / waterfall /
bail / parallel registration on an agent-loop event (agent/, tools/, llm/, approval/, system-prompt/, turn/), and
every `tools.guard(` / `tools.restrict(` call, writes the handler body (comments stripped, first 4,000 chars).
Output: out/handlers.jsonl  {bundle_id, event, file, body}

  ./run_sail.sh python3 -u ../experiment-v2/RQ2/scan_handlers.py      (from ~/dsh-plugin/2_extraction)
"""

import csv
import json
import os
import re
import subprocess
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "out"
IDS = set((OUT / "population_ids.txt").read_text().split())
CODE_EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
LOOP = r"(?:agent|tools|llm|approval|system-prompt|turn)/[A-Za-z0-9/:_.-]+"
ON = re.compile(r"""\.(?:on|once|serial|parallel|bail|waterfall)\(\s*['"](?P<ev>""" + LOOP +
                r""")['"]\s*,\s*(?:async\s+)?(?:function\s*\w*\s*)?\((?P<params>(?:[^()]|\([^()]*\))*)\)""")
GUARD = re.compile(r"""\btools\.(?P<ev>guard|restrict)\(\s*(?:async\s+)?(?:function\s*\w*\s*)?\((?P<params>(?:[^()]|\([^()]*\))*)\)""")
COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"\\])//[^\n]*", re.S)
MAX = 4000


def body_after(text, i):
    m = re.compile(r"\s*(?::[^={]{0,200}?)?\s*(=>)?\s*").match(text, i)
    j = m.end() if m else i
    if j < len(text) and text[j] == "{":
        depth, n = 0, j
        while n < len(text) and n < j + 30000:
            depth += {"{": 1, "}": -1}.get(text[n], 0)
            if depth == 0:
                return text[j:n + 1]
            n += 1
        return text[j:n]
    depth, n = 0, j
    while n < len(text) and n < j + 30000:
        c = text[n]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif c in ",;" and depth == 0:
            break
        n += 1
    return text[j:n]


def is_test(rel):
    segs = rel.lower().split("/")
    return bool(re.search(r"\.(test|spec|e2e|bench|stories)\.", segs[-1])) or any(
        s in ("__tests__", "test", "tests", "e2e", "fixtures", "__mocks__") for s in segs[:-1])


clones = {r["repo"]: r for r in csv.DictReader(open(ROOT / "data" / "clones.csv")) if r["clone_status"] == "ok"}
rows = [r for r in csv.DictReader(open(ROOT / "data" / "bundles.csv", encoding="utf-8"))
        if r["bundle_id"] in IDS and r["repo"] in clones]
by_repo = defaultdict(list)
for r in rows:
    by_repo[r["repo"]].append(r)
print(f"{len(rows):,} bundles in {len(by_repo):,} repositories", flush=True)
out = open(OUT / "handlers.jsonl", "w")
for k, (repo, rs) in enumerate(sorted(by_repo.items()), 1):
    base = clones[repo]["clone_path"]
    if not os.path.isdir(base):
        continue
    try:
        files = [f for f in subprocess.run(["git", "-C", base, "ls-files", "-z"], capture_output=True, timeout=600)
                 .stdout.decode("utf-8", "replace").split("\0") if f]
    except subprocess.TimeoutExpired:
        files = []
    pkg_dirs = sorted({os.path.dirname(f) for f in files if os.path.basename(f) == "package.json"}, key=len, reverse=True)
    owned = defaultdict(list)
    for f in files:
        if "node_modules/" in f:
            continue
        d = os.path.dirname(f)
        o = next((p for p in pkg_dirs if p == "" or d == p or d.startswith(p + "/")), None)
        owned[o].append(f)
    for r in rs:
        d = "" if r["dir"] in (".", "") else r["dir"].strip("/")
        for f in owned.get(d, []):
            rel = f[len(d) + 1:] if d else f
            if not f.endswith(CODE_EXT) or f.endswith((".d.ts", ".min.js")) or is_test(rel) or \
                    re.search(r"(^|/)(dist|lib|build)/", rel):
                continue
            path = os.path.join(base, f)
            try:
                if os.path.getsize(path) > 1_000_000:
                    continue
                text = COMMENT.sub("", open(path, encoding="utf-8", errors="replace").read())
            except OSError:
                continue
            for rx in (ON, GUARD):
                for m in rx.finditer(text):
                    out.write(json.dumps({"bundle_id": r["bundle_id"], "event": m.group("ev"), "file": rel,
                                          "body": body_after(text, m.end())[:MAX]}) + "\n")
    if k % 200 == 0:
        print(f"  {k}/{len(by_repo)}", flush=True)
out.close()
print("wrote", OUT / "handlers.jsonl", flush=True)
