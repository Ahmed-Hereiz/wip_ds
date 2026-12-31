"""Finding 1 -- the whole dependency graph: third-party bundles, official DSH packages, and npm libraries.

Node kinds
  third-party bundle   a package.json with dsh.bundle.patch (fixtures/examples excluded); one node per
                       package name (a name found in several repositories merges their dependencies)
  official package     any @deepseek-ai/* package (DeepSeek's npm scope: the harness and its plugins)
  npm library          any other package a bundle depends on that is not itself a bundle in the dataset
Edge A -> B: bundle A lists B in dependencies or peerDependencies (what it needs at run time;
devDependencies are build-only and left out). Bundles with no such dependency are not drawn.
Layout: Graphviz sfdp (force-directed, scales to ~10k nodes); node area grows with the number of edges;
edges are coloured like their target. A lens magnifies the client-UI neighbourhood on the right.
"""

import collections as C
import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, ConnectionPatch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import GREEN, INK, INK2, OUT, PRIMARY, ROOT, VERMILION, bundles, report

OFFICIAL = "@deepseek-ai/"
INSTALLED = Path.home() / "dsh-sandbox/app/node_modules/@deepseek-ai"   # official packages the DSH app installs

# ---------------------------------------------------------------- edges
keep = {(r["repo"], r["path"]) for r in bundles()}
man = [r for r in json.load(open(ROOT / "1_collection/output_sail/dsh_package_json_checked.json"))
       if r["population"] == "third_party" and (r["repo"], r["path"]) in keep]
names = {r["name"] for r in man}


def deps(m):
    out = set()
    for k in ("dependencies", "peerDependencies"):
        if isinstance(m.get(k), dict):
            out |= set(m[k])
    return out


edges = set()
for r in man:
    for d in deps(r["manifest"]):
        if d != r["name"]:
            edges.add((r["name"], d))


def kind(n):
    if n.startswith(OFFICIAL):
        return "official"
    return "bundle" if n in names else "library"


nodes = {n for e in edges for n in e}
indeg = C.Counter(b for _, b in edges)
outdeg = C.Counter(a for a, _ in edges)
K = {n: kind(n) for n in nodes}
with open(OUT / "f1_edges.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["source", "target", "target_kind"])
    for a, b in sorted(edges):
        w.writerow([a, b, K[b]])

# ---------------------------------------------------------------- layout (sfdp, cached)
POS = OUT / "f1_layout.json"
sig = f"{len(nodes)}-{len(edges)}-K1.0-rf2"
pos = None
if POS.exists():
    cached = json.load(open(POS))
    pos = cached["pos"] if cached.get("sig") == sig else None
if pos is None:
    ids = {n: i for i, n in enumerate(sorted(nodes))}
    dot = ["graph G {", 'graph [overlap=prism, outputorder=edgesfirst, K=1.0, repulsiveforce=2.0, smoothing=spring];', "node [shape=point];"]
    dot += [f"n{ids[a]} -- n{ids[b]};" for a, b in edges]
    dot.append("}")
    print(f"sfdp layout: {len(nodes):,} nodes, {len(edges):,} edges ...", flush=True)
    plain = subprocess.run(["sfdp", "-Tplain"], input="\n".join(dot), capture_output=True, text=True, check=True).stdout
    back = {f"n{i}": n for n, i in ids.items()}
    pos = {}
    for line in plain.splitlines():
        p = line.split()
        if p and p[0] == "node":
            pos[back[p[1]]] = (float(p[2]), float(p[3]))
    json.dump({"sig": sig, "pos": pos}, open(POS, "w"))

# ---------------------------------------------------------------- figure
COL = {"bundle": PRIMARY, "official": VERMILION, "library": GREEN}
LABEL = {"bundle": "third-party bundle (plugin)", "official": "official DSH package (@deepseek-ai/*)",
         "library": "npm library (ordinary software package)"}
n_kind = C.Counter(K.values())
e_kind = C.Counter(K[b] for _, b in edges)

deg = {n: indeg[n] + outdeg[n] for n in nodes}
SIZE = {"library": lambda n: 3 + 2.5 * math.sqrt(indeg[n]), "bundle": lambda n: 7 + 2.5 * math.sqrt(deg[n]),
        "official": lambda n: 10 + 3 * math.sqrt(indeg[n])}
EDGE = {"official": (.07, .3), "library": (.14, .3), "bundle": (.4, .45)}   # alpha, width (drawn in this order)


def draw(ax, keep_node, scale=1.0, edge_boost=1.0, clip=None, both=False):
    """Edges (coloured like their target, translucent so overlaps build up) then nodes (area ~ degree)."""
    arts = []
    for k, (alpha, lw) in EDGE.items():
        seg = [(pos[a], pos[b]) for a, b in edges if K[b] == k and ((keep_node(a) and keep_node(b)) if both else (keep_node(a) or keep_node(b)))]
        arts.append(ax.add_collection(LineCollection(seg, colors=COL[k], linewidths=lw * scale ** .5,
                                                     alpha=min(1, alpha * edge_boost), zorder=1)))
    for k, z in (("library", 2), ("bundle", 3), ("official", 4)):
        ns = sorted((n for n in nodes if K[n] == k and keep_node(n)), key=lambda n: deg[n])
        arts.append(ax.scatter([pos[n][0] for n in ns], [pos[n][1] for n in ns], s=[SIZE[k](n) * scale for n in ns],
                               c=COL[k], edgecolors="white", linewidths=.25 * scale ** .5, alpha=.95, zorder=z))
    if clip is not None:
        for a in arts:
            a.set_clip_path(clip)


# Lens: the client-UI neighbourhood -- official UI packages, react, and the bundles that use them.
LENS_C, LENS_R = (11.3, 7.3), 1.6
LENS_LABELS = ["react", "react-dom", "@deepseek-ai/dsh-client-ui-slots", "@deepseek-ai/dsh-client-ui-primitives",
               "@deepseek-ai/dsh-client-locale", "@deepseek-ai/dsh-client-ui-conversation"]
inside = lambda n: math.dist(pos[n], LENS_C) <= LENS_R * 1.05
LENS_LABELS += sorted((n for n in nodes if K[n] == "bundle" and inside(n)), key=lambda n: -deg[n])[:2]

W, H = 17, 9.4
fig = plt.figure(figsize=(W, H))
ax = fig.add_axes([.005, .01, .57, .98])
draw(ax, lambda n: True)
xs, ys = [p[0] for p in pos.values()], [p[1] for p in pos.values()]
pad = .01 * (max(xs) - min(xs))
ax.set_xlim(min(xs) - pad, max(xs) + pad)
ax.set_ylim(min(ys) - pad, max(ys) + pad)
ax.set_aspect("equal")
ax.axis("off")

D = 6.0                                                 # lens diameter in inches
lx = fig.add_axes([.6, .1, D / W, D / H], label="lens")
circle = Circle(LENS_C, LENS_R, transform=lx.transData, facecolor="white", edgecolor="none")
lx.add_patch(circle)
draw(lx, lambda n: math.dist(pos[n], LENS_C) <= LENS_R * 1.6, scale=9, edge_boost=3, clip=circle, both=True)
for n in LENS_LABELS:
    if inside(n):
        lx.annotate(n.replace(OFFICIAL, "@ds/"), pos[n], xytext=(0, 6 + math.sqrt(SIZE[K[n]](n) * 9) / 2),
                    textcoords="offset points", ha="center", fontsize=9, color=COL[K[n]], weight="bold", zorder=6,
                    bbox=dict(boxstyle="round,pad=.2", fc="white", ec="none", alpha=.85))
lx.add_patch(Circle(LENS_C, LENS_R, transform=lx.transData, fill=False, edgecolor=INK2, lw=1.4, zorder=7))
lx.set_xlim(LENS_C[0] - LENS_R * 1.01, LENS_C[0] + LENS_R * 1.01)
lx.set_ylim(LENS_C[1] - LENS_R * 1.01, LENS_C[1] + LENS_R * 1.01)
lx.set_aspect("equal")
lx.axis("off")
fig.text(.6 + D / W / 2, .085, "Zoom: the client-UI neighbourhood -- official UI packages,\nreact, and the bundles that build on them",
         ha="center", va="top", fontsize=10, color=INK2)

# the lens on the main graph, and the two tangent lines that carry it to the zoom
ax.add_patch(Circle(LENS_C, LENS_R, fill=False, edgecolor=INK2, lw=1.4, zorder=6))
for dy in (1, -1):
    fig.add_artist(ConnectionPatch((LENS_C[0], LENS_C[1] + dy * LENS_R), (LENS_C[0], LENS_C[1] + dy * LENS_R),
                                   coordsA=ax.transData, coordsB=lx.transData, color=INK2, lw=1, ls=(0, (4, 3)), zorder=6))

fig.legend(handles=[Line2D([], [], marker="o", ls="", color=COL[k], ms=8,
                           label=f"{LABEL[k]}: {n_kind[k]:,}  ({e_kind[k]:,} edges point to it)") for k in ("bundle", "official", "library")],
           frameon=False, loc="upper left", bbox_to_anchor=(.598, .885), fontsize=10, handletextpad=.3)
fig.text(.605, .955, "Who depends on what", fontsize=15, weight="bold", color=INK, va="top")
fig.text(.605, .915, f"{len(nodes):,} packages and {len(edges):,} run-time dependency edges", fontsize=11, color=INK2, va="top")
for ext in ("png", "pdf"):
    fig.savefig(OUT / f"f1_dependency_graph.{ext}", dpi=200)
plt.close(fig)
print("wrote", OUT / "f1_dependency_graph.png")
isolated = len(names - {a for a, _ in edges} - {b for _, b in edges})

# ---------------------------------------------------------------- numbers
installed = {f"{OFFICIAL}{p.name}" for p in INSTALLED.iterdir()} if INSTALLED.exists() else set()
off = [n for n in nodes if K[n] == "official"]
b_out = {n: C.Counter(K[b] for a, b in edges if a == n) for n in names if outdeg[n]}
lines = ["Finding 1: dependency graph (dependencies + peerDependencies)", "",
         f"bundles (unique names): {len(names):,} | with >= 1 run-time dependency: {len(b_out):,} | none: {len(names) - len(b_out):,}",
         f"nodes drawn: {len(nodes):,} = " + ", ".join(f"{k} {n_kind[k]:,}" for k in ("bundle", "official", "library")),
         f"edges: {len(edges):,} = " + ", ".join(f"to {k} {e_kind[k]:,} ({e_kind[k] / len(edges):.0%})" for k in ("official", "library", "bundle")),
         f"official names referenced: {len(off)} | among the {len(installed)} installed by the DSH app: {len(set(off) & installed)} | "
         f"not installed (older, optional, or invented names): {len(set(off) - installed)}",
         "", "bundles depending on ...:"]
for combo, c in C.Counter(tuple(k for k in ("official", "bundle", "library") if b_out[n][k]) for n in b_out).most_common():
    lines.append(f"  {' + '.join(combo)}: {c:,} ({c / len(b_out):.1%})")
lines.append("")
for k in ("official", "library", "bundle"):
    top = sorted((n for n in nodes if K[n] == k), key=lambda n: -indeg[n])[:15]
    lines.append(f"top {k}: " + ", ".join(f"{n} {indeg[n]:,}" for n in top))
od = sorted(outdeg[n] for n in b_out)
lines.append(f"\ndependencies per bundle (drawn): median {od[len(od) // 2]}, mean {sum(od) / len(od):.1f}, max {od[-1]}")
report("f1_dependency_graph", lines)
