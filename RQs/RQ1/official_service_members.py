"""The public interface of every DSH service at the end-of-collection commit.

DSH declares each service on the Cordis context: `declare module '@deepseek-ai/cordis' { interface Context { tools:
ToolRuntime } }`. For each such entry we take the declared type (class, interface, or object type) in DSH's own
TypeScript (packages/, tests left out) and its members, following `extends` to parent types declared in DSH.
A member is public unless it starts with _ or #, or is marked private / protected.
side: client when the Context entry is declared in a client file (packages/client/, or a src/client/ folder).
Output: data/official_service_members.csv (service, side, type, member, kind, public, package)
"""

import collections as C
import csv
import io
import re
import subprocess
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path.home() / "dsh-src" / "deepseek-harness-full"
COMMIT = "d02ea370ee15556a643207eeb21810c29ca8c437"
SKIP = re.compile(r"\.d\.ts$|(^|/)(tests?|__tests__|fixtures?|test-support|e2e)/|\.(test|spec)\.")
COMMENT = re.compile(r"/\*.*?\*/|(?<![:'\"\\])//[^\n]*", re.S)
DECL = re.compile(r"\b(?:export\s+)?(?:declare\s+)?(?:abstract\s+)?(class|interface)\s+(\w+)\s*(?:<[^{]*?>)?"
                  r"((?:\s+(?:extends|implements)\s+[^{]+?)?)\s*\{|\btype\s+(\w+)\s*(?:<[^=]*?>)?\s*=\s*\{")
CTXBLOCK = re.compile(r"\binterface\s+Context\s*\{")
ENTRY = re.compile(r"^\s*(?:readonly\s+)?['\"]?(\w+)['\"]?\??\s*:\s*([^\n;]+)", re.M)
MEMBER = re.compile(r"(?:^|[;\n])\s*((?:(?:public|private|protected|static|async|override|readonly|abstract|declare|get|set)"
                    r"\s+)*)(#?\w+)\s*\??\s*(<[^>()]{0,200}>)?\s*([(:=])")
SKIPWORDS = {"constructor", "if", "for", "while", "switch", "return", "catch", "new", "super", "await", "function"}


def block(text, j):
    depth = 0
    for n in range(j, min(len(text), j + 300000)):
        depth += {"{": 1, "}": -1}.get(text[n], 0)
        if depth == 0:
            return text[j:n + 1]
    return text[j:]


def top_level(body):
    out, depth, par = [], 0, 0
    for ch in body[1:-1]:
        if ch == "{":
            depth += 1
        elif ch == "(":
            par += 1
        if depth == 0 and par <= 1:
            out.append(ch if par == 0 or ch == "(" else " ")
        if ch == "}":
            depth -= 1
        elif ch == ")":
            par -= 1
    return "".join(out)


raw = subprocess.run(["git", "-C", str(REPO), "archive", COMMIT, "packages"], capture_output=True).stdout
files = {}
with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
    for m in tar.getmembers():
        if m.isfile() and re.search(r"\.tsx?$", m.name) and not SKIP.search(m.name):
            files[m.name] = COMMENT.sub("", tar.extractfile(m).read().decode("utf-8", "replace"))

pkg_of = lambda f: "/".join(f.split("/")[:3])
types = C.defaultdict(list)          # type name -> [(file, members {name: (kind, public)}, parents)]
entries = C.defaultdict(set)         # service -> {(type, side, package)}
for f, t in files.items():
    for m in DECL.finditer(t):
        name = m.group(2) or m.group(4)
        body = block(t, m.end() - 1)
        mem = {}
        for mods, n, _, sym in MEMBER.findall(top_level(body)):
            if n in SKIPWORDS:
                continue
            kind = "method" if sym == "(" else "property"
            pub = not (n.startswith(("_", "#")) or re.search(r"\b(private|protected)\b", mods))
            mem.setdefault(n, (kind, pub))
        parents = re.findall(r"\b([A-Z]\w*)\b", re.sub(r"<[^<>]*>", "", m.group(3) or ""))
        types[name].append((f, mem, parents))
    for m in CTXBLOCK.finditer(t):
        side = "client" if "/client/" in f or f.startswith("packages/client/") else "host"
        for svc, ty in ENTRY.findall(block(t, m.end() - 1)):
            ty = re.sub(r"<.*", "", ty.split("|")[0]).strip()
            ty = re.sub(r"^import\([^)]*\)\.", "", ty)          # import('./service.ts').ILayout
            if re.fullmatch(r"[A-Z]\w*", ty):
                entries[svc].add((ty, side, pkg_of(f)))


def members(ty, seen=()):
    if ty in seen or ty not in types:
        return {}
    out = {}
    for f, mem, parents in types[ty]:
        for p in parents:
            for k, v in members(p, seen + (ty,)).items():
                out.setdefault(k, v)
        out.update(mem)
    return out


with open(HERE / "data" / "official_service_members.csv", "w", newline="") as fo:
    w = csv.writer(fo)
    w.writerow(["service", "side", "type", "member", "kind", "public", "package"])
    n = C.Counter()
    for svc in sorted(entries):
        for ty, side, pkg in sorted(entries[svc]):
            for k, (kind, pub) in sorted(members(ty).items()):
                w.writerow([svc, side, ty, k, kind, pub, pkg])
                n[svc] += 1
print(len(entries), "services declared on the context |", sum(1 for s in entries if n[s]), "with members found")
