"""Finding 5 -- which bundles can break another bundle in the same profile (combination_conflicts.py)? A risky property per pattern, per bundle.

Each f5 pattern needs a partner, but it starts from something one bundle does on its own. Over the bundles in
repos with > 10 stars (one record per name, as in f5):
  R1 rewrites an official row      overrides the config of a row the shipped compositions insert (pattern 1)
  R2 turns off an official row     disables a shipped row (pattern 2)
  R3 patches someone else's row    overrides/disables a row that is neither official nor its own: it only works
                                   if another bundle inserts that row first (pattern 3)
  R4 cannot run on today's DSH     its DSH claim excludes the newest release (pattern 4); also: accepts a
                                   single release line only
  R5 React other than the host's   ships client code built for a React major other than DSH's 18 (pattern 5)
  R6 ends a waterfall              a waterfall listener that takes next and never uses it (pattern 6)
  R7 claims a shared agent name    an MCP server, preset or skill name another bundle also uses (pattern 7)
For each pattern: the bundles with the most conflicting partners (f5's potential pairs), and every real
profile where it occurs. Reuses f5_combination_conflicts.py (run in-process).
"""

import collections as C
import contextlib
import io
import itertools as it
import runpy
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import GREY, INK2, PRIMARY, VERMILION, report, save

HERE = Path(__file__).parent
with contextlib.redirect_stdout(io.StringIO()):
    f5 = runpy.run_path(str(HERE / "combination_conflicts.py"))
pool, official_ids, runtime, dist = f5["pool"], f5["official_ids"], f5["runtime"], f5["dist"]
conflicts, real_hits, B = f5["conflicts"], f5["real_hits"], f5["B"]
newest = max(runtime, key=lambda v: [int(x) if x.isdigit() else x for x in v.replace("-", ".").split(".")])
newest = "0.2.1-rc.4" if "0.2.1-rc.4" in runtime else newest   # newest release line at the end of collection


def line(v):
    return tuple(int(x) for x in v.split("-")[0].split(".")[:2])


name_users = C.defaultdict(lambda: C.defaultdict(set))
for x in pool:
    if x["s"]:
        for kind in ("mcp", "preset"):
            for n in x["s"][kind]:
                name_users[kind][n].add(x["id"])
    for n in x["skills"]:
        name_users["skill"][n].add(x["id"])

RISKS = [("R1", "1", "rewrites an official row's config"), ("R2", "2", "turns off an official row"),
         ("R3", "3", "patches a row only another bundle inserts"), ("R4", "4", "its DSH claim excludes today's DSH"),
         ("R5", "5", "client built for a React other than DSH's 18"), ("R6", "6", "a waterfall listener never hands on"),
         ("R7", "7", "uses an agent name another bundle also uses")]
has = C.defaultdict(set)
detail = C.defaultdict(C.Counter)
for x in pool:
    s, i = x["s"], x["id"]
    if s:
        for rid in set(s["cfg"]) & official_ids:
            has["R1"].add(i); detail["R1"][rid] += 1
        for rid in set(s["disable"]) & official_ids:
            has["R2"].add(i); detail["R2"][rid] += 1
        for rid in (set(s["cfg"]) | set(s["disable"])) - official_ids - s["ins_ids"]:
            has["R3"].add(i); detail["R3"][rid] += 1
        for kind in ("mcp", "preset"):
            for n in s[kind]:
                if len(name_users[kind][n]) > 1:
                    has["R7"].add(i); detail["R7"][f"{kind}:{n}"] += 1
    if x["accept"] is not None:
        if newest not in x["accept"]:
            has["R4"].add(i)
            detail["R4"]["accepts only 0.1.x" if all(line(v) < (0, 2) for v in x["accept"]) else "other"] += 1
        if len({line(v) for v in x["accept"]}) == 1:
            detail["R4"]["(any bundle) accepts a single release line"] += 1
    if x["react"] and x["react"] != 18:
        has["R5"].add(i); detail["R5"][f"React {x['react']}"] += 1
    if x["events"] and x["events"]["swallows"]:
        has["R6"].add(i)
        for e in x["events"]["swallows"]:
            detail["R6"][e] += 1
    for n in x["skills"]:
        if len(name_users["skill"][n]) > 1:
            has["R7"].add(i); detail["R7"][f"skill:{n}"] += 1

# partners per bundle and pattern (f5's potential pairs)
partners = C.defaultdict(C.Counter)
byid = {x["id"]: x for x in pool}
for a, b in it.combinations(pool, 2):
    if a["id"] in dist and b["id"] in dist:
        continue
    for p in {q for q, _ in conflicts(a, b)} | {q for q, _ in conflicts(b, a)}:
        partners[p][a["id"]] += 1
        partners[p][b["id"]] += 1

# ---------------------------------------------------------------- figure
# What the bundle does on its own (first line) and what happens when another bundle is in the same profile (second).
PLAIN = {"R1": ("Changes the settings of a plugin that DSH ships", "if another bundle changes them too, only one change is kept"),
         "R2": ("Disables a plugin that DSH ships", "bundles that need that plugin stop working"),
         "R3": ("Changes a plugin that only another bundle adds", "works only when that bundle is installed before it"),
         "R4": ("Accepts only older DSH versions", "with a bundle that needs a newer DSH, no DSH version fits both"),
         "R5": ("Its interface is built for React 19, DSH runs React 18", "its interface can fail, as DSH gives every bundle React 18"),
         "R6": ("An event listener that never calls next()", "the listeners of other bundles for that event never run"),
         "R7": ("Uses a skill, MCP server, or agent preset name of another bundle", "only one of the two can be used")}
real_profiles = {p: len({pid for pid, a, b, hs in real_hits if any(q == p for q, _ in hs)}) for _, p, _ in RISKS}
order = sorted(RISKS, key=lambda r: len(has[r[0]]))          # most bundles at the top
fig, ax = plt.subplots(figsize=(12, 5.2))
y = np.arange(len(order))
v = [len(has[r]) for r, _, _ in order]
ax.barh(y, v, color=PRIMARY, height=.6)
for yy, x_, (r, p, _) in zip(y, v, order):
    ax.text(x_, yy, f"  {x_:,} bundles ({x_ / len(pool):.1%})", va="center", fontsize=8.5, color=INK2)
    n_real = real_profiles[p]
    ax.text(1.02, yy, f"{n_real}", va="center", ha="center", fontsize=10, fontweight="bold",
            color=VERMILION if n_real else GREY, transform=ax.get_yaxis_transform())
ax.text(1.02, len(order) - .35, "public profiles\nwith this conflict", ha="center", va="bottom", fontsize=8,
        color=VERMILION, transform=ax.get_yaxis_transform())
ax.set_yticks(y)
ax.set_yticklabels([f"{PLAIN[r][0]}\n\u2192 {PLAIN[r][1]}" for r, _, _ in order], fontsize=8.5)
ax.set_xlim(0, max(v) * 1.3)
ax.set_xlabel(f"bundles (of {len(pool):,} in repositories with > 10 stars)")
ax.grid(axis="y", visible=False)
ax.set_title("Bundles that can break another bundle installed in the same DSH profile", loc="left", pad=28)
save(fig, "f5_conflict_prone_bundles")

# ---------------------------------------------------------------- numbers
anyr = set().union(*has.values())
lines = ["Finding 5: conflict-prone bundles (repos > 10 stars, one record per name)", "",
         f"bundles: {len(pool):,} | with at least one risky property: {len(anyr):,} ({len(anyr) / len(pool):.1%}) | "
         f"newest DSH release used for R4: {newest}", ""]
real_by_p = C.defaultdict(list)
for pid, a, b, hs in real_hits:
    for p, d in hs:
        real_by_p[p].append((pid, B[a]["name"], B[b]["name"], d))
for r, p, t in RISKS:
    lines.append(f"{r} {t}: {len(has[r]):,} bundles ({len(has[r]) / len(pool):.1%})")
    lines.append("   most common: " + ", ".join(f"{k} ({c})" for k, c in detail[r].most_common(6)))
    top = partners[p].most_common(5)
    lines.append("   most conflict-prone (partners in pattern " + p + "): " +
                 "; ".join(f"{byid[i]['name']} [{B[byid[i]['url']]['repo_stars']}★] {c:,}" for i, c in top))
    rp = real_by_p[p]
    lines.append(f"   real profiles: {len({x[0] for x in rp})}" + (":" if rp else ""))
    for pid, an, bn, d in rp[:8]:
        lines.append(f"      {pid}: {an} + {bn} -- {d}")
    if len(rp) > 8:
        lines.append(f"      ... {len(rp) - 8} more pairs (out/f5_pairs.csv)")
    lines.append("")
report("f5_conflict_prone_bundles", lines)
