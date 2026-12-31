"""Finding 4 -- does package.json match what the code imports? (reads out/imports.csv from scan_imports.py)

Per (bundle, package), from the code at the clone's HEAD (repos > 10 stars):
  runtime use     a value import in ordinary code (not test, not build tooling, not `import type`)
  any use         runtime, type-only, test or tooling import, or the patch inserts the package by name
  run-time declared   dependencies, peerDependencies or optionalDependencies
Mismatches:
  (a library imported only in client code is bundled into client.js, so neither undeclared nor dev only
  breaks it there; those are counted apart)
  undeclared      runtime use, declared nowhere: works only because something else installed it;
                  for an official package, DSH's compatibility check never sees it
  dev only        runtime use, declared only in devDependencies: users installing from npm do not get it
  unused          run-time declared, never used anywhere (also not inserted by the patch); for an official
                  peer this can still be deliberate: a plugin may reach a service through ctx (no import)
                  and declare the peer only so DSH checks compatibility
Client code (a client/ path or client.* file) is usually bundled, so an undeclared library there is
copied into client.js and does not break; it is reported separately. Target kinds as in f1.
"""

import collections as C
import csv
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import GREEN, INK2, OUT, PRIMARY, VERMILION, bundles, load, report, save

OFFICIAL = "@deepseek-ai/"
KINDS = [("official", "official DSH package", VERMILION), ("library", "npm library", GREEN), ("bundle", "another bundle", PRIMARY)]
PROBLEMS = [("undeclared", "imported at run time,\nnot declared anywhere"), ("dev only", "imported at run time,\ndeclared only as dev"),
            ("unused", "declared for run time,\nnever imported")]

names = {r["name"] for r in bundles()}
stars = {r["bundle_id"]: int(r["repo_stars"] or 0) for r in bundles()}
scan = {r["bundle_id"]: r for r in csv.DictReader(open(OUT / "imports_bundles.csv"))}
rows = list(csv.DictReader(open(OUT / "imports.csv")))
ok = {b for b, r in scan.items() if r["status"] == "ok" and int(r["files"]) > 0 and stars.get(b, 0) > 10}


def kind(p):
    return "official" if p.startswith(OFFICIAL) else "bundle" if p in names else "library"


def classify(r):
    decl = set(filter(None, r["declared_in"].split("+")))
    code, typ, test, tool = (int(r[k]) for k in ("import_code", "import_type_only", "import_test", "import_tooling"))
    run_decl = bool(decl & {"dep", "peer", "optional"})
    if code and not decl:
        return "undeclared"
    if code and decl == {"dev"}:
        return "dev only"
    if run_decl and not (code or typ or test or tool or int(r["in_patch"])):
        return "unused"
    return None


hits = C.defaultdict(set)          # (problem, kind) -> bundles
pairs = C.Counter()
client_only = C.Counter()
examples = C.defaultdict(list)
for r in rows:
    if r["bundle_id"] not in ok or r["package"].startswith("@types/"):
        continue
    p = classify(r)
    if not p:
        continue
    k = kind(r["package"])
    if p in ("undeclared", "dev only") and k == "library" and int(r["import_client"]) == int(r["import_code"]):
        client_only[p] += 1          # only in browser code, which the client build bundles into client.js
        continue
    hits[(p, k)].add(r["bundle_id"])
    pairs[(p, k)] += 1
    if len(examples[(p, k)]) < 4:
        examples[(p, k)].append(f"{r['name']} ({r['repo']}): {r['package']}")
any_bundle = {b for (p, k), bs in hits.items() for b in bs}

# ---------------------------------------------------------------- figure
fig, ax = plt.subplots(figsize=(10, 4))
y = np.arange(len(PROBLEMS))[::-1]
h = .26
for i, (k, label, color) in enumerate(KINDS):
    v = [len(hits[(p, k)]) / len(ok) * 100 for p, _ in PROBLEMS]
    ax.barh(y + (1 - i) * h, v, height=h, color=color, label=label)
    for yy, x, (p, _) in zip(y + (1 - i) * h, v, PROBLEMS):
        ax.text(x, yy, f" {x:.1f}% ({len(hits[(p, k)]):,})", va="center", fontsize=8, color=INK2)
ax.set_yticks(y)
ax.set_yticklabels([l for _, l in PROBLEMS], fontsize=9)
ax.set_xlim(0, max(len(bs) for bs in hits.values()) / len(ok) * 100 * 1.3 if hits else 1)
ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
ax.grid(axis="y", visible=False)
ax.legend(frameon=False, fontsize=8.5, loc="lower right", title="the package is", title_fontsize=8.5)
ax.set_title(f"Code vs package.json: share of bundles with each mismatch ({len(ok):,} bundles, repos > 10 stars)",
             loc="left", fontsize=10)
save(fig, "f4_import_mismatch")

# ---------------------------------------------------------------- numbers
st = C.Counter(r["status"] for b, r in scan.items() if stars.get(b, 0) > 10)
lines = ["Finding 4: imports in the code vs package.json (repos > 10 stars, clone HEAD)", "",
         f"bundles scanned: {sum(st.values()):,} ({', '.join(f'{k} {v:,}' for k, v in st.items())}) | with code: {len(ok):,}",
         f"bundles with at least one mismatch: {len(any_bundle):,} ({len(any_bundle) / len(ok):.1%})", ""]
for p, label in PROBLEMS:
    allb = set().union(*(hits[(p, k)] for k, _, _ in KINDS))
    lines.append(f"{label.replace(chr(10), ' ')}: {len(allb):,} bundles ({len(allb) / len(ok):.1%})")
    for k, kl, _ in KINDS:
        lines.append(f"    {kl}: {len(hits[(p, k)]):,} bundles, {pairs[(p, k)]:,} packages | e.g. " + "; ".join(examples[(p, k)][:3]))
lines += ["", "libraries imported only in client code (bundled into client.js, not counted): "
          f"undeclared {client_only['undeclared']:,}, dev only {client_only['dev only']:,}"]
top = C.Counter(r["package"] for r in rows if r["bundle_id"] in ok and classify(r) == "unused" and kind(r["package"]) == "official")
lines.append("most often declared-but-never-imported official packages: " + ", ".join(f"{p} {c}" for p, c in top.most_common(10)))
top = C.Counter(r["package"] for r in rows if r["bundle_id"] in ok and classify(r) == "dev only" and kind(r["package"]) == "official")
lines.append("most often dev-only official packages imported at run time: " + ", ".join(f"{p} {c}" for p, c in top.most_common(8)))
esc = {r["bundle_id"] for r in rows if r["bundle_id"] in ok and classify(r) in ("undeclared", "dev only")
       and (r["package"] == "@deepseek-ai/dsh" or r["package"].startswith("@deepseek-ai/dsh-"))}
lines.append(f"bundles importing at run time a @deepseek-ai/dsh* package that DSH's compatibility check cannot see "
             f"(undeclared or dev only): {len(esc):,} ({len(esc) / len(ok):.1%})")
top = C.Counter(r["package"] for r in rows if r["bundle_id"] in ok and classify(r) == "undeclared" and kind(r["package"]) == "official")
lines.append("most often undeclared official packages: " + ", ".join(f"{p} {c}" for p, c in top.most_common(10)))
top = C.Counter(r["package"] for r in rows if r["bundle_id"] in ok and classify(r) == "undeclared" and kind(r["package"]) == "library"
                and int(r["import_client"]) < int(r["import_code"]))
lines.append("most often undeclared libraries (outside client code): " + ", ".join(f"{p} {c}" for p, c in top.most_common(10)))
report("f4_import_mismatch", lines)
