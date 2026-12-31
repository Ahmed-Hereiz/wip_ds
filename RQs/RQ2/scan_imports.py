"""Run on sail (needs the clones): what each bundle's code imports vs what its package.json declares.

For every collected bundle in a cloned repository (bundles.csv x clones.csv, clone_status ok), at the
clone's HEAD:
  - read <bundle dir>/package.json (skipped if the bundle is gone at HEAD)
  - read the bundle's tracked code files (git ls-files under its dir; .ts .tsx .mts .cts .js .jsx .mjs
    .cjs .vue .svelte; not .d.ts, *.min.js, node_modules, or files over 1 MB; files of a nested
    package.json belong to that package, not this one)
  - extract every module request: import/export ... from 'x', import 'x', import('x'), require('x'),
    require.resolve('x'); `import type` / `export type` are marked type-only
  - keep package names only (@scope/name or name); drop relative paths, node: and Node built-ins,
    aliases (@/, ~/, #, virtual:, $), URLs, and the bundle's own name
  - mark where each request sits: "test" (test/spec files, __tests__/, test(s)/, e2e/, fixtures/),
    "tooling" (*.config.*, scripts/, bin/ build scripts), or "code"; and whether it is in client code
    (a path segment client/ or a file named client.*)
  - collect package names the patch inserts by name (cordis.patch.yml etc.): a dependency used through
    composition, not import
Writes one row per (bundle, package) that is imported or declared:
  out/imports.csv   bundle_id, repo, dir, name (package.json name), package, declared_in (dep|peer|dev|optional, '+'),
                    import_code, import_type_only, import_test, import_tooling, import_client, in_patch
and out/imports_bundles.csv (one row per bundle: files scanned, requests, status).

  ./run_sail.sh python3 -u ../experiment/RQ2/scan_imports.py      (from ~/dsh-plugin/2_extraction)
"""

import csv
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = Path(os.environ.get("SCAN_DATA", ROOT / "data"))
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)

CODE_EXT = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue", ".svelte")
BUILTINS = set("""assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns
domain events fs http http2 https inspector module net os path perf_hooks process punycode querystring readline repl
stream string_decoder sys timers tls trace_events tty url util v8 vm wasi worker_threads zlib test sqlite""".split())
REQ = re.compile(r"""(?x)
    (?P<kw>\bimport\s+type\b|\bexport\s+type\b|\bimport\b|\bexport\b)[^'"`;]*?\bfrom\s*['"](?P<a>[^'"\n]+)['"]
  | \bimport\s*['"](?P<b>[^'"\n]+)['"]
  | \bimport\s*\(\s*['"](?P<c>[^'"\n]+)['"]\s*\)
  | \brequire(?:\.resolve)?\s*\(\s*['"](?P<d>[^'"\n]+)['"]\s*\)
""")
COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"\\])//[^\n]*", re.S)
PATCH_NAME = re.compile(r"""^\s*-?\s*name:\s*['"]?([@A-Za-z0-9._/-]+)""", re.M)


def package_of(spec):
    spec = spec.split("?")[0].split("#")[0].strip()
    if not spec or spec.startswith((".", "/", "node:", "@/", "~", "#", "virtual:", "$", "http:", "https:", "data:", "bun:", "jsr:")):
        return None
    parts = spec.split("/")
    name = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
    if spec.startswith("@") and len(parts) < 2:
        return None
    if name in BUILTINS or not re.match(r"^(@[a-z0-9][\w.-]*/)?[a-z0-9][\w.-]*$", name, re.I):
        return None
    return name


def where(path):
    p = path.lower()
    segs = p.split("/")
    base = segs[-1]
    if re.search(r"\.(test|spec|e2e|bench|stories)\.", base) or any(s in ("__tests__", "test", "tests", "e2e", "fixtures", "__mocks__")
                                                                     for s in segs[:-1]):
        return "test"
    if re.search(r"\.config\.|^(vite|vitest|tsdown|tsup|rollup|webpack|eslint|esbuild|playwright)\b", base) or \
            any(s in ("scripts", "tools", "build") for s in segs[:-1]):
        return "tooling"
    return "code"


def git_files(repo_path):
    out = subprocess.run(["git", "-C", repo_path, "ls-files", "-z"], capture_output=True, timeout=600)
    return [f for f in out.stdout.decode("utf-8", "replace").split("\0") if f]


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


clones = {r["repo"]: r for r in load("clones.csv") if r["clone_status"] == "ok"}
rows = [r for r in load("bundles.csv") if r["repo"] in clones and r["path_kind"] != "fixture_or_example"]
by_repo = defaultdict(list)
for r in rows:
    by_repo[r["repo"]].append(r)
print(f"{len(rows):,} bundles in {len(by_repo):,} cloned repositories", flush=True)

pairs_f = open(OUT / "imports.csv", "w", newline="")
pw = csv.writer(pairs_f)
pw.writerow(["bundle_id", "repo", "dir", "name", "package", "declared_in", "import_code", "import_type_only",
             "import_test", "import_tooling", "import_client", "in_patch"])
bund_f = open(OUT / "imports_bundles.csv", "w", newline="")
bw = csv.writer(bund_f)
bw.writerow(["bundle_id", "repo", "dir", "name", "status", "files", "requests", "packages_imported", "packages_declared"])

for n_repo, (repo, rs) in enumerate(sorted(by_repo.items()), 1):
    base = clones[repo]["clone_path"]
    if not os.path.isdir(base):
        for r in rs:
            bw.writerow([r["bundle_id"], repo, r["dir"], r["name"], "no clone dir", 0, 0, 0, 0])
        continue
    try:
        files = git_files(base)
    except subprocess.TimeoutExpired:
        files = []
    pkg_dirs = sorted({os.path.dirname(f) for f in files if os.path.basename(f) == "package.json"}, key=len, reverse=True)

    def owner(f):
        d = os.path.dirname(f)
        for p in pkg_dirs:
            if p == "" or d == p or d.startswith(p + "/"):
                return p
        return None

    owners = defaultdict(list)
    for f in files:
        if f.endswith(CODE_EXT) and not f.endswith((".d.ts", ".min.js")) and "node_modules/" not in f:
            owners[owner(f)].append(f)

    for r in rs:
        d = "" if r["dir"] in (".", "") else r["dir"].strip("/")
        pj = os.path.join(base, d, "package.json")
        try:
            m = json.load(open(pj, encoding="utf-8"))
        except (OSError, ValueError):
            bw.writerow([r["bundle_id"], repo, r["dir"], r["name"], "no package.json at HEAD", 0, 0, 0, 0])
            continue
        own = m.get("name") if isinstance(m.get("name"), str) else r["name"]
        declared = defaultdict(set)
        for field, tag in (("dependencies", "dep"), ("peerDependencies", "peer"), ("devDependencies", "dev"),
                           ("optionalDependencies", "optional")):
            if isinstance(m.get(field), dict):
                for k in m[field]:
                    declared[k].add(tag)
        use = defaultdict(lambda: {"code": 0, "type": 0, "test": 0, "tooling": 0, "client": 0})
        n_req = 0
        for f in owners.get(d, []):
            path = os.path.join(base, f)
            try:
                if os.path.getsize(path) > 1_000_000:
                    continue
                text = COMMENT.sub("", open(path, encoding="utf-8", errors="replace").read())
            except OSError:
                continue
            rel = f[len(d) + 1:] if d else f
            ctx = where(rel)
            client = "/client/" in "/" + rel.lower() or os.path.basename(rel).lower().startswith("client.")
            for mt in REQ.finditer(text):
                spec = mt.group("a") or mt.group("b") or mt.group("c") or mt.group("d")
                pkg = package_of(spec)
                if not pkg or pkg == own:
                    continue
                n_req += 1
                u = use[pkg]
                type_only = mt.group("kw") is not None and mt.group("kw").split()[-1] == "type"
                if ctx == "code":
                    u["type" if type_only else "code"] += 1
                else:
                    u[ctx] += 1
                u["client"] += client and ctx == "code" and not type_only
        in_patch = set()
        for pf in [p.strip() for p in r["patch_files"].split("|") if p.strip()] or ["cordis.patch.yml"]:
            try:
                in_patch |= set(PATCH_NAME.findall(open(os.path.normpath(os.path.join(base, d, pf)), encoding="utf-8",
                                                        errors="replace").read()))
            except OSError:
                pass
        in_patch = {package_of(n) or n for n in in_patch}
        for pkg in sorted(set(use) | set(declared)):
            u = use.get(pkg, {"code": 0, "type": 0, "test": 0, "tooling": 0, "client": 0})
            pw.writerow([r["bundle_id"], repo, r["dir"], own, pkg, "+".join(sorted(declared.get(pkg, ()))),
                         u["code"], u["type"], u["test"], u["tooling"], u["client"], int(pkg in in_patch)])
        bw.writerow([r["bundle_id"], repo, r["dir"], own, "ok", len(owners.get(d, [])), n_req, len(use), len(declared)])
    if n_repo % 50 == 0 or n_repo == len(by_repo):
        print(f"  {n_repo:,}/{len(by_repo):,} repositories", flush=True)
        pairs_f.flush(); bund_f.flush()
print("wrote", OUT / "imports.csv", "and", OUT / "imports_bundles.csv")
