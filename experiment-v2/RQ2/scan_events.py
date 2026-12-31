"""Run on sail (needs the clones): event listeners and shipped skills of each bundle, for f5 (patterns 6, 7).

Same bundles and file ownership as scan_imports.py (tracked code files under the bundle's dir, nested
package.json dirs excluded; tests skipped). For every listener registration `<x>.on('event', handler)`:
  event            the event name (literal strings only)
  next_param       the handler's last parameter is named next/nxt/proceed (a waterfall listener)
  calls_next       the handler body calls or returns next(...)
  mentions_next    the body mentions next at all (calling it, or handing it to a helper); a waterfall
                   listener with next_param and no mention always ends the chain
  return_wo_next   the body has a `return` statement that does not involve next -- a path that ends the
                   chain without handing on to the listeners after it
The body is the brace-balanced block after the parameter list (arrow or function), capped at 30k chars.
Skills: every SKILL.md under the bundle dir; the skill name is its frontmatter `name:`, else its folder.
Writes out/events.csv and out/skills.csv.

  ./run_sail.sh python3 -u ../experiment/RQ2/scan_events.py      (from ~/dsh-plugin/2_extraction)
"""

import csv
import os
import re
import subprocess
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = Path(os.environ.get("SCAN_DATA", ROOT / "data"))
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)
CODE_EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
ON = re.compile(r"""\.on\(\s*['"](?P<ev>[A-Za-z0-9/:_.-]+)['"]\s*,\s*(?:async\s+)?(?:function\s*\w*\s*)?\((?P<params>(?:[^()]|\([^()]*\))*)\)""")
COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"\\])//[^\n]*", re.S)
NEXT = re.compile(r"^(next|nxt|proceed|_next)$")


def body_after(text, i):
    """The handler body after its parameter list: a brace block if it starts with { (after `=>` or a return
    type), otherwise the arrow's expression up to the comma or bracket that closes it. Capped at 30k chars."""
    j = i
    m = re.compile(r"\s*(?::[^={]{0,200}?)?\s*(=>)?\s*").match(text, j)
    j = m.end() if m else j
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


def where(path):
    p = path.lower()
    segs = p.split("/")
    return "test" if re.search(r"\.(test|spec|e2e|bench|stories)\.", segs[-1]) or any(
        s in ("__tests__", "test", "tests", "e2e", "fixtures", "__mocks__") for s in segs[:-1]) else "code"


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


clones = {r["repo"]: r for r in load("clones.csv") if r["clone_status"] == "ok"}
rows = [r for r in load("bundles.csv") if r["repo"] in clones and r["path_kind"] != "fixture_or_example"]
by_repo = defaultdict(list)
for r in rows:
    by_repo[r["repo"]].append(r)
print(f"{len(rows):,} bundles in {len(by_repo):,} cloned repositories", flush=True)

ef = open(OUT / "events.csv", "w", newline="")
ew = csv.writer(ef)
ew.writerow(["bundle_id", "repo", "dir", "name", "event", "next_param", "calls_next", "mentions_next", "return_wo_next", "file"])
sf = open(OUT / "skills.csv", "w", newline="")
sw = csv.writer(sf)
sw.writerow(["bundle_id", "repo", "dir", "name", "skill", "path"])

for n_repo, (repo, rs) in enumerate(sorted(by_repo.items()), 1):
    base = clones[repo]["clone_path"]
    if not os.path.isdir(base):
        continue
    try:
        out = subprocess.run(["git", "-C", base, "ls-files", "-z"], capture_output=True, timeout=600)
        files = [f for f in out.stdout.decode("utf-8", "replace").split("\0") if f]
    except subprocess.TimeoutExpired:
        files = []
    pkg_dirs = sorted({os.path.dirname(f) for f in files if os.path.basename(f) == "package.json"}, key=len, reverse=True)

    def owner(f):
        d = os.path.dirname(f)
        for p in pkg_dirs:
            if p == "" or d == p or d.startswith(p + "/"):
                return p
        return None

    owned = defaultdict(list)
    for f in files:
        if "node_modules/" not in f:
            owned[owner(f)].append(f)
    for r in rs:
        d = "" if r["dir"] in (".", "") else r["dir"].strip("/")
        for f in owned.get(d, []):
            path = os.path.join(base, f)
            rel = f[len(d) + 1:] if d else f
            if os.path.basename(f) == "SKILL.md":
                try:
                    head = open(path, encoding="utf-8", errors="replace").read(4000)
                except OSError:
                    continue
                m = re.search(r"^---\s*\n(.*?)\n---", head, re.S)
                nm = re.search(r"^name:\s*['\"]?([^'\"\n]+)", m.group(1), re.M) if m else None
                sw.writerow([r["bundle_id"], repo, r["dir"], r["name"],
                             (nm.group(1).strip() if nm else os.path.basename(os.path.dirname(f))), rel])
                continue
            if not f.endswith(CODE_EXT) or f.endswith((".d.ts", ".min.js")) or where(rel) == "test":
                continue
            try:
                if os.path.getsize(path) > 1_000_000:
                    continue
                text = COMMENT.sub("", open(path, encoding="utf-8", errors="replace").read())
            except OSError:
                continue
            for m in ON.finditer(text):
                params = [p.strip().split(":")[0].split("=")[0].strip() for p in re.sub(r"\([^()]*\)|<[^<>]*>", "", m.group("params")).split(",")
                          if p.strip()]
                has_next = bool(params) and bool(NEXT.match(params[-1].lstrip(".")))
                body = body_after(text, m.end())
                nxt = params[-1].lstrip(".") if has_next else "next"
                calls = bool(re.search(rf"\b{re.escape(nxt)}\s*\(|return\s+{re.escape(nxt)}\b|\b{re.escape(nxt)}\s*\)", body))
                rets = [ln for ln in re.findall(r"\breturn\b[^;\n]*", body) if nxt not in ln]
                mentions = bool(re.search(rf"\b{re.escape(nxt)}\b", body))
                ew.writerow([r["bundle_id"], repo, r["dir"], r["name"], m.group("ev"), int(has_next), int(calls), int(mentions),
                             int(has_next and bool(rets)), rel])
    if n_repo % 100 == 0 or n_repo == len(by_repo):
        print(f"  {n_repo:,}/{len(by_repo):,} repositories", flush=True)
        ef.flush(); sf.flush()
print("wrote", OUT / "events.csv", "and", OUT / "skills.csv")
