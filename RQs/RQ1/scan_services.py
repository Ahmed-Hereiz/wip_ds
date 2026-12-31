"""Services at the method level, from the same loaded code as scan_layers.py (runs on sail).

Per bundle:
  calls      "svc.member" the code calls or reads on a service: ctx.svc.m(...), this.ctx.svc.m, an alias
             (const s = ctx.svc; s.m(...)), or destructuring (const { m } = ctx.svc)
  provided   for each class whose instance becomes a service (super(ctx, 'svc')), or that extends another class:
             [class, service or "", parent, @deepseek-ai package or "", [methods it defines]]
  provide_obj  for ctx.provide('svc', { ... }) with an inline object: [svc, [keys]]
With --official: the same for DSH's own packages (TypeScript at the end-of-collection commit), written to
data/official_service_methods.jsonl, one record per package.
Output: out/services.jsonl
"""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scan_layers as SL  # noqa: E402

CTX = r"(?:this\.ctx|this\.context|ctx|context)"
CHAIN = re.compile(r"\b" + CTX + r"\.(\w+)(?:\?)?\.(\w+)\s*(\(|<)?")
ALIAS = re.compile(r"\b(?:const|let|var)\s+(\w+)\s*(?::[^=]{0,80})?=\s*" + CTX + r"\.(\w+)\s*[;\n]")
DESTR = re.compile(r"\b(?:const|let|var)\s*\{([^}]{1,300})\}\s*=\s*" + CTX + r"\.(\w+)\s*[;\n]")
CLASS = re.compile(r"\bclass\s+(\w+)(?:\s*<[^>{]{0,200}>)?\s+extends\s+([\w.]+)(?:\s*<[^{]{0,300}?>)?[^{]{0,300}\{"
                   r"|\b(\w+)\s*=\s*class(?:\s+(?!extends\b)\w+)?\s+extends\s+([\w.]+)[^{]{0,300}\{")
SUPER = re.compile(r"\bsuper\(\s*(?:ctx|context|this\.ctx|parent)\s*,\s*['\"`](\w+)['\"`]")
METHOD = re.compile(r"^\s{1,8}(?:(?:public|protected|private|static|async|override|readonly|abstract|declare|get|set)\s+)*"
                    r"(#?\w+)\s*(?:<[^>()]{0,200}>)?\s*\(", re.M)
PROVIDE_OBJ = re.compile(r"\.provide\(\s*['\"`](\w+)['\"`]\s*,\s*\{")
KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "function", "constructor", "super", "await", "new"}


def block(text, i):
    """text from the '{' at or after i to its matching '}'."""
    j = text.find("{", i)
    if j < 0:
        return ""
    depth = 0
    for n in range(j, min(len(text), j + 200000)):
        depth += {"{": 1, "}": -1}.get(text[n], 0)
        if depth == 0:
            return text[j:n + 1]
    return text[j:]


def top_level(body):
    """only the lines at the first nesting level of a class body (its members)."""
    out, depth = [], 0
    for ch in body[1:-1]:
        if ch == "{":
            depth += 1
        if depth == 0:
            out.append(ch)
        if ch == "}":
            depth -= 1
    return "".join(out)


def scan_text(t, imp, res):
    for svc, m, call in CHAIN.findall(t):
        res["calls"].add(f"{svc}.{m}" + ("()" if call else ""))
    for alias, svc in ALIAS.findall(t):
        for m in re.findall(r"\b" + re.escape(alias) + r"(?:\?)?\.(\w+)\s*(\(|<)?", t):
            res["calls"].add(f"{svc}.{m[0]}" + ("()" if m[1] else ""))
    for names, svc in DESTR.findall(t):
        for n in names.split(","):
            n = n.split(":")[0].split("=")[0].strip()
            if re.fullmatch(r"\w+", n):
                res["calls"].add(f"{svc}.{n}")
    for m in CLASS.finditer(t):
        cls, parent = m.group(1) or m.group(3), m.group(2) or m.group(4)
        body = block(t, m.end() - 1)
        sv = SUPER.search(body)
        meths = sorted({x for x in METHOD.findall(top_level(body)) if x not in KEYWORDS})
        res["provided"].add((cls, sv.group(1) if sv else "", parent, imp.get(parent.split(".")[0], ""), tuple(meths)))
    for m in PROVIDE_OBJ.finditer(t):
        body = block(t, m.end() - 1)
        keys = re.findall(r"(?:^|[,{]\s*)(?:async\s+)?['\"]?(\w+)['\"]?\s*(?::|\()", top_level(body), re.M)
        res["provide_obj"].add((m.group(1), tuple(sorted(set(keys)))))


def new_res(**kw):
    return {**kw, "calls": set(), "provided": set(), "provide_obj": set()}


def finish(res):
    res["calls"] = sorted(res["calls"])
    res["provided"] = sorted([list(x[:4]) + [list(x[4])] for x in res["provided"]])
    res["provide_obj"] = sorted([[s, list(k)] for s, k in res["provide_obj"]])
    return res


def scan(job):
    r, other_dirs = job
    d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
    cs = SL.code_scan
    listing = cs.git(r["repo"], "ls-tree", "-r", "--name-only", r["commit"], "--", d or ".").splitlines()
    files = [f for f in listing if cs.SRC.search(f) and not cs.NEVER.search(f[len(d):])
             and not any(f.startswith(o) for o in other_dirs)]
    used, how = cs.reachable(r, d, files)
    res = new_res(bundle_id=r["bundle_id"], files=len(used))
    for f in used:
        t = SL.COMMENT.sub("", cs.git(r["repo"], "show", f"{r['commit']}:{f}")[:cs.MAX_BYTES])
        scan_text(t, SL.imports(t), res)
    return finish(res)


def official():
    """DSH's own packages: TypeScript sources at the end-of-collection commit (full clone), tests left out."""
    import subprocess
    from collections import defaultdict
    repo, commit = Path.home() / "dsh-src" / "deepseek-harness-full", "d02ea370ee15556a643207eeb21810c29ca8c437"
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, errors="replace").stdout
    by = defaultdict(list)
    for f in git("ls-tree", "-r", "--name-only", commit, "--", "packages", "apps").splitlines():
        if re.search(r"\.(ts|tsx)$", f) and not re.search(r"\.d\.ts$|(^|/)(tests?|__tests__|fixtures?|test-support)/|\.(test|spec)\.", f):
            parts = f.split("/")
            by["/".join(parts[:3]) if parts[0] == "packages" else "/".join(parts[:2])].append(f)
    with open(HERE / "data" / "official_service_methods.jsonl", "w") as out:
        for pkg in sorted(by):
            try:
                name = json.loads(git("show", f"{commit}:{pkg}/package.json")).get("name", pkg)
            except json.JSONDecodeError:
                name = pkg
            res = new_res(package=name, path=pkg)
            for f in by[pkg]:
                t = SL.COMMENT.sub("", git("show", f"{commit}:{f}"))
                scan_text(t, SL.imports(t), res)
            out.write(json.dumps(finish(res)) + "\n")


def main():
    import csv
    from collections import defaultdict
    allrows = list(csv.DictReader(open(SL.ROOT / "data" / "bundles.csv", encoding="utf-8")))
    rows = [r for r in allrows if r["bundle_id"] in SL.IDS]
    dirs = defaultdict(set)
    for r in allrows:
        dirs[r["repo"]].add("" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/")
    jobs = [(r, [o for o in dirs[r["repo"]] if o != m and o.startswith(m)])
            for r in rows for m in ["" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"]]
    print(f"{len(jobs)} bundles", flush=True)
    with open(SL.OUT / "services.jsonl", "w") as f, ThreadPoolExecutor(8) as pool:
        for i, x in enumerate(pool.map(scan, jobs), 1):
            f.write(json.dumps(x) + "\n")
            if i % 250 == 0:
                print(f"  {i}/{len(jobs)}", flush=True)
    print("wrote", SL.OUT / "services.jsonl", flush=True)


if __name__ == "__main__":
    official() if "--official" in sys.argv else main()
