"""Exploration -- what each bundle's cordis.patch.yml changes in DSH's profile, and how broadly.

Population: common.population() (1,914 bundles). DSH's profile: the 187 rows of its base and web-app layers at the end
of collection (official_rows.csv; their settings and on/off state in experiment-v3/RQ2/conflicts.py), grouped by DSH's
own package groups (official_groups.py -> data/official_row_groups.json; packages/README.md).
Each top-level step of a bundle's patches (rows inside agent presets are not counted) is one of:
  own plugin       inserts a row with a new id that loads the bundle's own package
  DeepSeek part    inserts a row with a new id that loads a DeepSeek package (e.g. an agent preset, an MCP client)
  copy             inserts a row DSH ships, with DSH's package and DSH's settings: no change (not counted)
  settings         gives a DSH row settings that differ from DSH's own (a config step, or a copy with other settings)
  removed          turns off a DSH row that DSH's composed web profile runs (turning off a row DSH itself already
                   turns off, e.g. the tool rows web-app moves into agent presets, repeats DSH: no change)
  enabled          turns on a DSH row that DSH's composed web profile turns off
  own copy         inserts a row DSH ships, loading the bundle's own copy of the DeepSeek package (clone-and-own)
Per bundle: changes to DSH = settings + removed + enabled + own copy; DSH groups changed = DSH package groups with at
least one such change.
Output: out/f6_change_counts.png/.pdf (total changes, breadth), out/f6_top_bundles.png/.pdf (top 15 x DSH groups), out/f6_change_counts.txt, out/f6_change_counts.csv,
out/f6_change_details.json (every changed DSH row per bundle, for the manual check).
"""

import collections as C
import contextlib
import csv
import io
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import gaussian_kde

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0]))
sys.path.insert(0, str(HERE.parent / "RQ2"))
from common import BLUE, GREEN, GREY, INK2, MUTED, ORANGE, PURPLE, VERMILION, report  # noqa: E402
with contextlib.redirect_stdout(io.StringIO()):
    import conflicts as K  # noqa: E402
rq3, rq4 = K.rq3, K.rq4
GROUP = json.load(open(HERE / "data" / "official_row_groups.json"))
GROUP = {i: g for i, g in GROUP.items() if i in K.DSH_ROWS}
GROUP_ROWS = C.Counter(GROUP.values())
def _norm(x):
    if isinstance(x, dict):
        return {str(k): _norm(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_norm(v) for v in x]
    return x if isinstance(x, (int, float, bool, type(None))) else str(x)


same = lambda a, b: json.dumps(_norm(a or {}), sort_keys=True) == json.dumps(_norm(b or {}), sort_keys=True)

KINDS = [("own", "own plugins added", BLUE), ("part", "DeepSeek parts added", GREY), ("settings", "DSH settings changed", ORANGE),
         ("removed", "DSH rows removed", VERMILION), ("enabled", "DSH rows enabled", GREEN), ("owncopy", "DSH rows run from own copy", PURPLE)]
R, DETAIL = [], {}
for b in K.BY:
    s = K.STEPS[b]
    own, part, copies, owncopy, settings = set(), set(), set(), set(), set(s["override"]) & K.DSH_ROWS
    if b in K.SNAP:
        for op in rq4.ops_of(K.SNAP[b]["patches"].values()):
            for e, _, via in rq3.walk(op.get("insert") or []):
                if not isinstance(e, dict) or not e.get("name") or via == "preset":
                    continue
                i, p = str(e.get("id", "")), str(e["name"])
                if i not in K.DSH_ROWS:
                    (part if p.startswith("@deepseek-ai/") else own).add(p if not p.startswith("@deepseek-ai/") else i)
                elif not p.startswith("@deepseek-ai/"):
                    owncopy.add(i)
                elif isinstance(e.get("config"), dict) and e["config"] and not same(e["config"], K.DSH_CONFIG.get(i)):
                    settings.add(i)
                else:
                    copies.add(i)
    settings = {i for i in settings if i not in s["override"] or not same(s["override"][i], K.DSH_CONFIG.get(i))}
    ch = {"settings": settings,
          "removed": {i for i in s["off"] & K.DSH_ROWS if K.DSH_STATE.get(i) != "off"},   # DSH already ships these off
          "enabled": {i for i in s["on"] & K.DSH_ROWS if K.DSH_STATE.get(i) == "off"},
          "owncopy": owncopy}
    repeats = (s["off"] & K.DSH_ROWS) - ch["removed"]
    changed = set().union(*ch.values())
    groups = C.Counter(GROUP.get(i, "?") for i in changed)
    r = {"bundle": b, "name": K.NAME[b], "repo": K.REPO[b], "stars": int(K.BY[b]["repo_stars"] or 0),
         "own": len(own), "part": len(part), "copies": len(copies), "repeats": len(repeats), **{k: len(v) for k, v in ch.items()},
         "dsh_changes": len(changed), "groups": len(groups)}
    R.append(r)
    if changed:
        DETAIL[b] = {"name": K.NAME[b], "own_plugins": sorted(own), "deepseek_parts": sorted(part), "copies": sorted(copies),
                     **{k: sorted(v) for k, v in ch.items()},
                     "by_group": {g: {"changed": sorted(i for i in changed if GROUP.get(i) == g), "dsh_rows": GROUP_ROWS[g]}
                                  for g in sorted(groups, key=lambda g: -groups[g])}}
with open(HERE / "out" / "f6_change_counts.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(R[0]))
    w.writeheader()
    w.writerows(sorted(R, key=lambda r: (-r["groups"], -r["own"])))
json.dump(DETAIL, open(HERE / "out" / "f6_change_details.json", "w"), indent=1, ensure_ascii=False)

# ---------------------------------------------------------------- figure 1: total changes and breadth
TOP = sorted([r for r in R if r["groups"]], key=lambda r: (-r["groups"], -r["own"], -r["dsh_changes"]))[:15]
for r in R:
    r["total"] = sum(r[k] for k, _, _ in KINDS)
fig, (a, b) = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"wspace": .25})
v = np.array([r["total"] for r in R if r["total"] > 0])
xs = np.linspace(0, np.log10(v.max() * 1.2), 400)
lv = np.log10(v) + np.random.default_rng(0).normal(0, .02, len(v))   # jitter: counts are integers
a.fill_between(xs, gaussian_kde(lv, bw_method=.25)(xs), color=BLUE, alpha=.25, lw=0)
a.plot(xs, gaussian_kde(lv, bw_method=.25)(xs), color=BLUE, lw=2)
a.set_xticks(np.log10([1, 2, 5, 10, 20, 50, 100]))
a.set_xticklabels([1, 2, 5, 10, 20, 50, 100])
a.set_xlabel("changes per bundle (log scale)")
a.set_ylabel("density")
a.set_title("(a) Changes per bundle", loc="left")

ng = C.Counter(min(r["groups"], 8) for r in R)
xb = np.arange(0, 9)
bars = b.bar(xb, [ng[x] for x in xb], color=[GREY] + [BLUE] * 8, width=.72)
for x, rect in zip(xb, bars):
    b.text(x, rect.get_height() * 1.15, f"{ng[x]:,}", ha="center", fontsize=8, color=INK2)
b.set_yscale("log")
b.set_ylim(.8, max(ng.values()) * 4)
b.set_xticks(xb)
b.set_xticklabels([str(x) for x in range(8)] + ["8+"])
b.set_xlabel("DSH package groups changed")
b.set_ylabel("bundles (log scale)")
b.set_title("(b) Breadth of changes to DSH", loc="left")
b.grid(axis="x", visible=False)
for ext in ("png", "pdf"):
    fig.savefig(HERE / "out" / f"f6_change_counts.{ext}", dpi=200, bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------- figure 2: top bundles x DSH groups
cols = sorted({g for r in TOP for g in DETAIL[r["bundle"]]["by_group"]}, key=lambda g: -sum(g in DETAIL[r["bundle"]]["by_group"] for r in TOP))
cnt = lambda r, g: len(DETAIL[r["bundle"]]["by_group"].get(g, {}).get("changed", []))
M = np.array([[cnt(r, g) / GROUP_ROWS[g] for g in cols] for r in TOP])
fig, c = plt.subplots(figsize=(13, 5.6))
im = c.imshow(np.where(M > 0, M, np.nan), cmap="Blues", vmin=0, vmax=1, aspect="auto")
for y, r in enumerate(TOP):
    for x, g in enumerate(cols):
        if cnt(r, g):
            c.text(x, y, str(cnt(r, g)), ha="center", va="center", fontsize=7, color="white" if M[y, x] > .55 else INK2)
c.set_xticks(range(len(cols)))
c.set_xticklabels(cols, rotation=55, ha="right", fontsize=8)
c.set_yticks(range(len(TOP)))
c.set_yticklabels([r["name"] for r in TOP], fontsize=8)
c.set_xticks(np.arange(-.5, len(cols)), minor=True)
c.set_yticks(np.arange(-.5, len(TOP)), minor=True)
c.grid(which="minor", color="white", linewidth=1.2)
c.grid(which="major", visible=False)
c.tick_params(which="minor", length=0)
cb = fig.colorbar(im, ax=c, fraction=.02, pad=.02)
cb.set_label("share of the group's rows changed", fontsize=8)
cb.ax.tick_params(labelsize=7.5)
c.set_title("DSH rows changed per package group, top 15 bundles", loc="left", fontsize=10)
for ext in ("png", "pdf"):
    fig.savefig(HERE / "out" / f"f6_top_bundles.{ext}", dpi=200, bbox_inches="tight")
plt.close(fig)

# ---------------------------------------------------------------- report
n = len(R)
L = [f"bundles {n:,} | DSH rows {len(GROUP)} in {len(GROUP_ROWS)} package groups"]
for k, label, _ in KINDS + [("copies", "copies of DSH rows (no change)", None), ("repeats", "turn-offs DSH already makes (no change)", None)]:
    v = [r[k] for r in R]
    L.append(f"  {label:32s} bundles {sum(x > 0 for x in v):5,} ({sum(x > 0 for x in v) / n:.1%}) | rows {sum(v):6,} | max {max(v)}")
L.append(f"change DSH (>= 1 change): {sum(1 for r in R if r['dsh_changes']):,} ({sum(1 for r in R if r['dsh_changes']) / n:.1%}) | "
         f"only add (own plugins / DeepSeek parts), no change: {sum(1 for r in R if not r['dsh_changes'] and (r['own'] or r['part'])):,}")
L.append("bundles by DSH groups changed: " + ", ".join(f"{k}: {v}" for k, v in sorted(C.Counter(r['groups'] for r in R).items())))
L += ["", "top 15 by groups changed, then own plugins (own / parts / settings / removed / enabled / own copy | copies):"]
for r in TOP:
    L.append(f"  {r['name']:40s} groups {r['groups']:2d} | {r['own']}/{r['part']}/{r['settings']}/{r['removed']}/{r['enabled']}/{r['owncopy']} | "
             f"{r['copies']} | {r['repo']} ({r['stars']:,}*)")
    for g, x in DETAIL[r["bundle"]]["by_group"].items():
        L.append(f"      {g} ({len(x['changed'])}/{x['dsh_rows']}): {', '.join(x['changed'])}")
report("f6_change_counts", L)
