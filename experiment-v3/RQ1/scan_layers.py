"""Run on sail (needs the clones): how each bundle's code connects to the harness, layer by layer.

Population: data/population_ids.txt (repos > 10 stars, one record per name; 1,914 bundles).
Files: the code DSH loads, followed from the package entries (main / module / exports, incl. ./client) through
relative imports, read at the collected commit, so code and patch describe the same snapshot
(experiment/RQ3/code_scan.reachable, as in v2's scan_outside.py). Test, fixture, and example files, and nested
bundles of the same repository, are left out. Bundles with no loadable entry get scan_from = "no_entry".
Comments are stripped.

Per bundle (out/layers.jsonl):
  provides   service names it provides:  super(ctx, 'x')  |  ctx.provide('x')
  extends    [class, parent, package of the parent if imported from @deepseek-ai/*]  (subclassing an official
             service class provides that service under the parent's name, e.g. extends CompactionEngine)
  inject     service names it declares as needed:  inject = [...] / inject: [...] / inject: { x: ... }
  ctx_keys   ctx.<x> / this.ctx.<x> it reads
  registers  <service>.<method> calls that add to a service:  ctx.tools.register(, ctx.slots.register(,
             ctx.webServer.register(, ctx.systemPrompt.section(, ctx.tools.guard(, ...
  listens    events it subscribes to:  .on('e' / .once('e'
  emits      events it dispatches:  .emit( / .serial( / .parallel( / .bail( / .waterfall(  with 'e' as the first or
             second argument
  tools      tool names it registers:  defineTool({ name: 'x' / tools.register({ name: 'x'
  routes     HTTP paths it registers:  webServer.register({ path: '/x' / webServer.registerUpgrade({ path: '/x'
  slots      UI cells it registers:  slots.register({ name: 'slot', id: 'cell' })  as "slot#cell"
  handlers   per listener with a parameter list: [event, takes_next, calls_next, returns_decision, returns_value]
             takes_next: a second parameter named next; calls_next: the body calls or hands on next;
             returns_decision: returns a stop decision ({ kind: 'deny' | 'reject' | 'ask' | 'abort' | 'cancel' | ... })
             or an approval answer ('allowed' / 'denied' / 'cancelled'); a changed result such as
             { kind: 'enter', messages } after next() is not a stop;
             returns_value: returns something other than next(), undefined, or nothing

    scp scan_layers.py data/population_ids.txt sail:~/dsh-plugin/experiment-v3/RQ1/...
    ssh sail 'cd ~/dsh-plugin/2_extraction && ./run_sail.sh python3 -u ../experiment-v3/RQ1/scan_layers.py'
"""

import csv
import json
import os
import re
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
IDS = set((HERE / "data" / "population_ids.txt").read_text().split())
sys.path.insert(0, str(ROOT / "experiment" / "RQ3"))
import code_scan  # noqa: E402
CODE = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue")
BUILT = re.compile(r"(^|/)(dist|lib|build|out)/")
COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"\\])//[^\n]*", re.S)
Q = r"""['"`]"""
PROVIDE = re.compile(r"\bsuper\(\s*(?:ctx|context|this\.ctx|parent)\s*,\s*" + Q + r"(\w+)" + Q + r"|\.provide\(\s*" + Q + r"(\w+)" + Q)
EXTENDS = re.compile(r"\bclass\s+(\w+)\s+extends\s+([\w.]+)|\b(\w+)\s*=\s*class(?:\s+(?!extends\b)\w+)?\s+extends\s+([\w.]+)")
IMPORT = re.compile(r"""import\s+(?:type\s+)?([^'"`;]+?)\s+from\s+['"](@deepseek-ai/[\w./-]+)['"]""")
INJECT_LIST = re.compile(r"\binject\s*[:=]\s*\[([^\]]{0,600})\]")
INJECT_OBJ = re.compile(r"\binject\s*[:=]\s*\{([^{}]{0,600}(?:\{[^{}]*\}[^{}]{0,300})*)\}")
NAME = re.compile(Q + r"(\w+)" + Q)
KEY = re.compile(r"(?:^|[,{]\s*)['\"]?(\w+)['\"]?\s*:", re.M)
CTXKEY = re.compile(r"\b(?:ctx|this\.ctx|context)\.(\w+)")
REGISTER = re.compile(r"\b(?:ctx|this\.ctx|context)\.(\w+)\.(register\w*|guard|restrict|section|add\w*|define\w*|"
                      r"mount\w*|tap\w*|use)\s*\(")
LISTEN = re.compile(r"\.(?:on|once)\(\s*" + Q + r"([\w/:.-]+)" + Q)
TOOLNAME = re.compile(r"(?:defineTool|tools\.register)\(\s*(?:defineTool\(\s*)?\{[^}]{0,800}?\bname\s*:\s*" + Q + r"([\w.:-]+)" + Q, re.S)
ROUTE = re.compile(r"webServer\.register(?:Upgrade)?\(\s*\{[^}]{0,600}?\bpath\s*:\s*" + Q + r"([^'\"`]+)" + Q, re.S)
SLOT = re.compile(r"slots\.register\(\s*\{([^{}]{0,400})\}")
SLOTNAME = re.compile(r"\bname\s*:\s*" + Q + r"([\w.:-]+)" + Q)
SLOTID = re.compile(r"\b(?:id|key)\s*:\s*" + Q + r"([\w.:-]+)" + Q)
LISTEN_FULL = re.compile(r"\.(?:on|once)\(\s*" + Q + r"(?P<ev>[\w/:.-]+)" + Q + r"\s*,\s*(?:async\s+)?(?:function\s*\w*\s*)?"
                         r"\((?P<params>(?:[^()]|\([^()]*\))*)\)")
DECISION = re.compile(r"return\s+(?:await\s+)?(?:Promise\.resolve\(\s*)?\{\s*kind\s*:\s*" + Q +
                      r"(?:deny|denied|reject|rejected|ask|abort|stop|skip|cancel|cancelled|block|blocked)" + Q +
                      r"|return\s+" + Q + r"(?:allowed|allowed-once|allowed-always|denied|cancelled)" + Q)
VALUE = re.compile(r"\breturn\s+(?!;|\}|undefined\b|void\b|null\b|next\b|await\s+next\b|next\(\))\S")
# DSH events whose next() is the 3rd parameter (signatures at d02ea37); all other waterfall events take it 2nd
NEXT_POS = {"system-prompt/assemble": 3, "tools/post-execute": 3, "connection/request": 3,
            "fs/edit-intent": 3, "fs/write-intent": 3}
EMIT = re.compile(r"\.(?:emit|serial|parallel|bail|waterfall)\(\s*(?:[\w.\[\]]+\s*,\s*)?" + Q + r"([\w/:.-]+)" + Q)


def imports(text):
    """local name -> @deepseek-ai package, for named and default imports."""
    out = {}
    for spec, pkg in IMPORT.findall(text):
        for part in re.split(r"[{},]", spec):
            part = part.strip()
            if not part or part.startswith("*"):
                continue
            local = part.split(" as ")[-1].strip().replace("type ", "")
            if re.fullmatch(r"\w+", local):
                out[local] = pkg
    return out


def body_after(text, i):
    """The listener's body after its parameter list (as in v2's scan_handlers.py)."""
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
    return "return " + text[j:n]


def scan(job):
    r, other_dirs = job
    d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
    listing = code_scan.git(r["repo"], "ls-tree", "-r", "--name-only", r["commit"], "--", d or ".").splitlines()
    files = [f for f in listing if code_scan.SRC.search(f) and not code_scan.NEVER.search(f[len(d):])
             and not any(f.startswith(o) for o in other_dirs)]
    used, how = code_scan.reachable(r, d, files)
    res = {"bundle_id": r["bundle_id"], "scan_from": how, "files": len(used), "provides": set(), "extends": set(),
           "inject": set(), "ctx_keys": set(), "registers": set(), "listens": set(), "emits": set(),
           "tools": set(), "routes": set(), "slots": set(), "handlers": set()}
    for f in used:
        t = COMMENT.sub("", code_scan.git(r["repo"], "show", f"{r['commit']}:{f}")[:code_scan.MAX_BYTES])
        imp = imports(t)
        for a, b in PROVIDE.findall(t):
            res["provides"].add(a or b)
        for c1, p1, c2, p2 in EXTENDS.findall(t):
            cls, parent = c1 or c2, p1 or p2
            res["extends"].add((cls, parent, imp.get(parent.split(".")[0], "")))
        for m in INJECT_LIST.findall(t):
            res["inject"] |= set(NAME.findall(m))
        for m in INJECT_OBJ.findall(t):
            inner = re.sub(r"\{[^{}]*\}", "", m)
            res["inject"] |= (set(KEY.findall(inner)) - {"required", "optional"}) | set(NAME.findall(inner))
        res["ctx_keys"] |= set(CTXKEY.findall(t))
        res["registers"] |= {f"{s}.{m}" for s, m in REGISTER.findall(t)}
        res["listens"] |= set(LISTEN.findall(t))
        res["emits"] |= set(EMIT.findall(t))
        res["tools"] |= set(TOOLNAME.findall(t))
        res["routes"] |= set(ROUTE.findall(t))
        for m in SLOT.finditer(t):
            n, i = SLOTNAME.search(m.group(1)), SLOTID.search(m.group(1))
            if n:
                res["slots"].add(n.group(1) + "#" + (i.group(1) if i else ""))
        for m in LISTEN_FULL.finditer(t):
            params = [x.strip().split(":")[0].split("=")[0].strip() for x in m.group("params").split(",")]
            body = body_after(t, m.end())
            k = NEXT_POS.get(m.group("ev"), 2) - 1  # next() is the 3rd parameter of some DSH events
            nx = params[k] if len(params) > k and re.fullmatch(r"\w+", params[k] or "") else ""
            calls = bool(nx) and bool(re.search(r"\b" + nx + r"\b(?!\s*:)", body))
            res["handlers"].add((m.group("ev"), bool(nx), calls, bool(DECISION.search(body)), bool(VALUE.search(body))))
    for key in ("provides", "inject", "ctx_keys", "registers", "listens", "emits", "tools", "routes", "slots"):
        res[key] = sorted(res[key])
    res["handlers"] = sorted(map(list, res["handlers"]))
    res["extends"] = sorted(map(list, res["extends"]))
    return res


def main():
    allrows = list(csv.DictReader(open(ROOT / "data" / "bundles.csv", encoding="utf-8")))
    rows = [r for r in allrows if r["bundle_id"] in IDS]
    dirs = defaultdict(set)
    for r in allrows:
        dirs[r["repo"]].add("" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/")
    jobs = []
    for r in rows:
        mine = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
        jobs.append((r, [o for o in dirs[r["repo"]] if o != mine and o.startswith(mine)]))
    print(f"{len(jobs)} bundles", flush=True)
    with open(OUT / "layers.jsonl", "w") as f, ThreadPoolExecutor(8) as pool:
        for i, x in enumerate(pool.map(scan, jobs), 1):
            f.write(json.dumps(x) + "\n")
            if i % 250 == 0:
                print(f"  {i}/{len(jobs)}", flush=True)
    print("wrote", OUT / "layers.jsonl", flush=True)


if __name__ == "__main__":
    main()
