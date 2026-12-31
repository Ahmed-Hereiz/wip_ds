"""Finding 1 -- what DSH bundles depend on: official DSH packages, npm libraries, and other bundles.

Edges come from out/f1_edges.csv (f1_dependency_graph.py: bundle -> package it lists in dependencies or
peerDependencies, target classified as official / library / bundle). Population: common.population() (repos > 10
stars, one record per name), so f1 matches the other RQ2 findings.
(a) bundles by the kinds of packages they depend on
(b) bundles that depend on official packages of each part of the harness (an official package is mapped to a part
    by its name, PARTS below)
(c) the npm libraries and the bundles that most bundles depend on
"""

import collections as C
import csv
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import GREEN, GREY, INK2, ORANGE, OUT, PRIMARY, population, report, save

PARTS = [  # (part, regex on the official name without @deepseek-ai/), first match wins
    ("Plugin framework", r"^cordis|^schemastery|^cosmokit|^dsh-(scope|util|invariants|atomic-write|timeout|home-paths|typert|cordis|chunked|base$|deque)"),
    ("User interface", r"^dsh-client|^dsh-web$|^dsh-brand|^dsh-host-webserver"),
    ("Models & credentials", r"^dsh-llm|default-model|token-meter|credentials|deepseek-account|authorization|anonymous"),
    ("Tools & execution", r"^dsh-tools?$|^dsh-tool-|^dsh-(fs|subprocess|shell|mcp|attachment|sandbox|browser|computer|bash|pwsh|code-runtime|terminal|web-|api-speech)"),
    ("Agent, prompts & skills", r"^dsh-(agent|system-prompt|subagent|compaction|commands|skill|jobs|user-|permission|"
                                r"plan|goal|persona|workflow|command|preset)"),
    ("Sessions & storage", r"^dsh-(session|storage|workspace|api-)"),
    ("Settings", r"^dsh-settings"),
    ("DSH app", r"^dsh$|^dsh-(app|launch|cmdline|desktop|tui|headless|acp|config|hmr|plugin|inventory)"),
]


def part(name):
    n = name.replace("@deepseek-ai/", "").replace("dsh-experimental-", "dsh-").replace("dsh-deepseek-llm", "dsh-llm")
    return next((p for p, rx in PARTS if re.search(rx, n)), "Experimental features")


P = population()
E = [r for r in csv.DictReader(open(OUT / "f1_edges.csv")) if r["source"] in P]
N = len(P)
kinds = C.defaultdict(set)
for r in E:
    kinds[r["source"]].add(r["target_kind"])
combo = C.Counter()
for n in P:
    k = kinds.get(n, set())
    combo["no run-time dependency" if not k else "another bundle" if "bundle" in k else
          "official + npm libraries" if k == {"official", "library"} else "official packages only" if k == {"official"}
          else "npm libraries only"] += 1
by_part = C.defaultdict(set)
for r in E:
    if r["target_kind"] == "official":
        by_part[part(r["target"])].add(r["source"])
lib = C.Counter(r["target"] for r in E if r["target_kind"] == "library")
bun = C.Counter(r["target"] for r in E if r["target_kind"] == "bundle")
edges = C.Counter(r["target_kind"] for r in E)

# ---------------------------------------------------------------- figure
fig, (a, b, c) = plt.subplots(1, 3, figsize=(15, 4.6), gridspec_kw={"width_ratios": [.8, 1.1, 1.1], "wspace": .9})
ORDER = [("official packages only", ORANGE), ("official + npm libraries", "#F2C866"), ("npm libraries only", GREEN),
         ("another bundle", PRIMARY), ("no run-time dependency", GREY)]
left = 0
for lab, col in ORDER:
    v = combo[lab]
    a.bar(0, v, bottom=left, color=col, width=.55, label=lab)
    a.text(.33, left + v / 2, f"{lab}\n{v:,} ({v / N:.1%})", va="center", fontsize=7.5, color=INK2)
    left += v
a.set_xlim(-.4, 1.6)
a.set_ylim(0, N)
a.set_xticks([])
a.set_ylabel("bundles")
a.grid(visible=False)
a.spines["bottom"].set_visible(False)
a.set_title("(a) What bundles depend on", loc="left")

parts = sorted(by_part, key=lambda p: len(by_part[p]))
yb = np.arange(len(parts))
b.barh(yb, [len(by_part[p]) for p in parts], color=ORANGE, height=.6)
for y, p in zip(yb, parts):
    b.text(len(by_part[p]) + 8, y, f"{len(by_part[p]):,} ({len(by_part[p]) / N:.1%})", va="center", fontsize=7.5,
           color=INK2)
b.set_yticks(yb)
b.set_yticklabels(parts, fontsize=8.5)
b.set_xlim(0, max(len(v) for v in by_part.values()) * 1.3)
b.set_xlabel("bundles")
b.grid(axis="y", visible=False)
b.set_title("(b) Parts of the harness they depend on", loc="left")

top = [(n, v, GREEN) for n, v in lib.most_common(10)] + [(n, v, PRIMARY) for n, v in bun.most_common(6)]
yc = np.arange(len(top))[::-1]
c.barh(yc, [v for _, v, _ in top], color=[col for *_, col in top], height=.6)
for y, (n, v, _) in zip(yc, top):
    c.text(v + 4, y, f"{v:,}", va="center", fontsize=7.5, color=INK2)
c.set_yticks(yc)
c.set_yticklabels([n for n, *_ in top], fontsize=8)
c.set_xlabel("bundles that depend on it")
c.grid(axis="y", visible=False)
c.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=GREEN), plt.Rectangle((0, 0), 1, 1, color=PRIMARY)],
         labels=["npm library", "another bundle"], frameon=False, fontsize=8, loc="lower right")
c.set_title("(c) Most used libraries and bundles", loc="left")
save(fig, "f1_dependencies")

# ---------------------------------------------------------------- numbers
T = sum(edges.values())
report("f1_dependencies", [
    f"Finding 1: what bundles depend on (repos > 10 stars, one record per name) | bundles {N:,} | "
    f"with >= 1 run-time dependency {len(kinds):,} ({len(kinds) / N:.1%})",
    f"dependencies {T:,}: official {edges['official']:,} ({edges['official'] / T:.1%}), library {edges['library']:,} "
    f"({edges['library'] / T:.1%}), bundle {edges['bundle']:,} ({edges['bundle'] / T:.1%})",
    "bundles by kinds: " + ", ".join(f"{k} {v:,} ({v / N:.1%})" for k, v in combo.most_common()),
    "parts: " + ", ".join(f"{p} {len(by_part[p]):,}" for p in sorted(by_part, key=lambda p: -len(by_part[p]))),
    "top official: " + ", ".join(f"{k} {v}" for k, v in C.Counter(r["target"] for r in E if r["target_kind"] == "official").most_common(10)),
    "top libraries: " + ", ".join(f"{k} {v}" for k, v in lib.most_common(15)),
    "top bundles: " + ", ".join(f"{k} {v}" for k, v in bun.most_common(10)),
    "unmapped official: " + ", ".join(sorted({r["target"] for r in E if r["target_kind"] == "official" and part(r["target"]) == "Experimental features"}))[:600]])
