"""Names that bundles register into DSH services, so collisions can be found (run on sail; needs the clones).

Population and files: as experiment-v3/RQ1/scan_layers.py (the code DSH loads, followed from the package entries,
at the collected commit; experiment/RQ3/code_scan.reachable). Literal names only (template strings skipped); calls must go through the Cordis context (ctx. / this.ctx.),
so bundled third-party libraries with their own register() APIs are not counted.
With --official, scans the official packages of the DSH release in ~/dsh-sandbox instead (lib/*.js), so DSH's
own names come from the same patterns.

Per bundle (out/names.jsonl, or data/official_names.jsonl with --official):
  tools     tool names:      defineTool({ name: 'x' ...  |  tools.register({ name: 'x' ...
  commands  command names:   commands.register({ name: 'x' ...  |  commands.register('x', ...
  routes    web paths:       ctx.webServer.register({ ... path: '/x' ... | registerUpgrade | route objects
                             { kind: 'exact'|'prefix', path: '/x' } built apart from the call, and X_PATH = '/x' constants
                             in files that register routes
  slots     UI cells:        slots.register({ name: 'slot', id: 'cell', priority? ...  ->  "slot#cell"
  skills    skill names:     skills.register({ name: 'x' ...

    ./run_sail.sh python3 -u ../experiment-v3/RQ2/scan_names.py          (from ~/dsh-plugin/2_extraction)
    python3 scan_names.py --official                                        (locally)
"""

import csv
import json
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
Q = r"""['"`]"""
CTX = r"\b(?:ctx|this\.ctx|context|parent)\."   # calls through the Cordis context, not bundled third-party libraries
LIT = r"""['"]([^'"`$\s]{1,120})['"]|`([^`$\s]{1,120})`"""
COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"\\])//[^\n]*", re.S)
OPEN = {
    "tools": re.compile(r"\b(?:defineTool|" + CTX + r"tools\.register)\(\s*(?:defineTool\(\s*)?\{"),
    "commands": re.compile(CTX + r"commands\.register\(\s*\{"),
    "routes": re.compile(CTX + r"webServer\.register(?:Upgrade)?\(\s*\{"),
    "slots": re.compile(CTX + r"slots\.register\(\s*\{"),
    "skills": re.compile(CTX + r"skills\.register\(\s*\{"),
}
CMD_STR = re.compile(CTX + r"commands\.register\(\s*(?:" + LIT + ")")
# route objects built apart from the register call: { kind: 'exact' | 'prefix', path: '/x' } (either order)
ROUTE_CONST = re.compile(r"\b\w*(?:PATH|ROUTE|Path|Route)\w*\s*=\s*['\"](/[^'\"`$\s]*)['\"]")
ROUTE_OBJ = re.compile(r"\bkind\s*:\s*['\"](?:exact|prefix)['\"]\s*,\s*path\s*:\s*['\"](/[^'\"`$\s]*)['\"]|"
                       r"\bpath\s*:\s*['\"](/[^'\"`$\s]*)['\"]\s*,\s*kind\s*:\s*['\"](?:exact|prefix)['\"]")
KEY = lambda k: re.compile(r"\b" + k + r"\s*:\s*(?:" + LIT + ")")


def first(rx, s):
    m = rx.search(s)
    return (m.group(1) or m.group(2)) if m else None


def names(t):
    out = defaultdict(set)
    for kind, rx in OPEN.items():
        for m in rx.finditer(t):
            body = t[m.end():m.end() + 700]
            if kind == "routes":
                p = first(KEY("path"), body)
                if p:
                    out[kind].add(p)
            elif kind == "slots":
                n, i = first(KEY("name"), body), first(KEY("id"), body)
                if n:
                    out[kind].add(f"{n}#{i or ''}")
            else:
                n = first(KEY("name"), body)
                if n:
                    out[kind].add(n)
    for a, b in CMD_STR.findall(t):
        out["commands"].add(a or b)
    for a, b in ROUTE_OBJ.findall(t):
        out["routes"].add(a or b)
    if out["routes"] or re.search(r"webServer\.register", t):   # path constants count only in code that registers routes
        out["routes"] |= set(ROUTE_CONST.findall(t))
    return {k: sorted(v) for k, v in out.items()}


def official():
    nm = Path.home() / "dsh-sandbox" / "app" / "node_modules" / "@deepseek-ai"
    with open(HERE / "data" / "official_names.jsonl", "w") as f:
        for pkg in sorted(nm.iterdir()):
            t = "\n".join(COMMENT.sub("", p.read_text(errors="replace")) for p in sorted((pkg / "lib").glob("*.js"))) \
                if (pkg / "lib").is_dir() else ""
            f.write(json.dumps({"package": "@deepseek-ai/" + pkg.name, **names(t)}) + "\n")
    print("wrote", HERE / "data" / "official_names.jsonl")


def bundles():
    sys.path.insert(0, str(ROOT / "experiment" / "RQ3"))
    import code_scan
    ids = set((ROOT / "experiment-v3" / "RQ1" / "data" / "population_ids.txt").read_text().split())
    allrows = list(csv.DictReader(open(ROOT / "data" / "bundles.csv", encoding="utf-8")))
    dirs = defaultdict(set)
    for r in allrows:
        dirs[r["repo"]].add("" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/")

    def scan(r):
        d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
        other = [o for o in dirs[r["repo"]] if o != d and o.startswith(d)]
        listing = code_scan.git(r["repo"], "ls-tree", "-r", "--name-only", r["commit"], "--", d or ".").splitlines()
        files = [f for f in listing if code_scan.SRC.search(f) and not code_scan.NEVER.search(f[len(d):])
                 and not any(f.startswith(o) for o in other)]
        used, _ = code_scan.reachable(r, d, files)
        t = "\n".join(COMMENT.sub("", code_scan.git(r["repo"], "show", f"{r['commit']}:{f}")[:code_scan.MAX_BYTES])
                      for f in used)
        return {"bundle_id": r["bundle_id"], **names(t)}

    rows = [r for r in allrows if r["bundle_id"] in ids]
    (HERE / "out").mkdir(exist_ok=True)
    with open(HERE / "out" / "names.jsonl", "w") as f, ThreadPoolExecutor(8) as pool:
        for i, x in enumerate(pool.map(scan, rows), 1):
            f.write(json.dumps(x) + "\n")
            if i % 250 == 0:
                print(f"  {i}/{len(rows)}", flush=True)
    print("wrote", HERE / "out" / "names.jsonl", flush=True)


if __name__ == "__main__":
    official() if "--official" in sys.argv else bundles()
