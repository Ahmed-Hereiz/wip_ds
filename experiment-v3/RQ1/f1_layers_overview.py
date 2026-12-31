"""Finding 1 -- in which layers of the harness bundles act, and whether they only add to it or change what DSH ships.

Population: common.population() (1,914 bundles; bundles without code count as not using the code layers).
Layers and what counts (layers.py):
  Config         inserts its own rows | changes the settings of a row DSH ships | turns off a row DSH ships |
                 turns on a row DSH ships turned off
  Services       uses a DSH service | provides a service of its own | replaces a DSH service
  Registrations  adds items to a DSH service (tools, UI cells, routes, prompt sections, commands, ...)
  Events         listens to a DSH event it can only observe | listens to a DSH event where it can change or stop
                 the result (waterfall / serial / bail)
Output: out/f1_layers_overview.png/.pdf, out/f1_layers_overview.txt
"""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import BLUE, INK, INK2, ORANGE, SKY, VERMILION, report, save  # noqa: E402
import layers  # noqa: E402

F = layers.facts()
N = len(F)
count = lambda pred: sum(1 for x in F.values() if pred(x))
USE, ADD, CAN, CHANGE = "uses what DSH offers", "adds its own", "may change DSH behavior", "changes what DSH ships"
COLOR = {USE: SKY, ADD: BLUE, CAN: ORANGE, CHANGE: VERMILION}
ROWS = [
    ("Config (cordis.patch.yml)", [
        ("inserts its own plugin rows", ADD, lambda x: x["own_rows"]),
        ("changes the settings of a row DSH ships", CHANGE, lambda x: x["override"]),
        ("turns off a row DSH ships", CHANGE, lambda x: x["off"]),
        ("turns on a row DSH ships turned off", CHANGE, lambda x: x["on"])]),
    ("Services (ctx.<name>)", [
        ("uses a DSH service", USE, lambda x: x["use"]),
        ("provides a service of its own", ADD, lambda x: x["provide_new"]),
        ("replaces a DSH service", CHANGE, lambda x: x["replace"])]),
    ("Registrations (service.register(...))", [
        ("adds items to a DSH service", ADD, lambda x: x["registers"])]),
    ("Events (ctx.on('event', ...))", [
        ("listens to a DSH event", USE, lambda x: x["listen"]),
        ("listens at a moment where DSH lets it change the result", CAN, lambda x: x["listen_change"])]),
]

fig, ax = plt.subplots(figsize=(9.5, 5.4))
y, ticks, labels, bold, lines = 0, [], [], [], [f"bundles {N:,} | with code {count(lambda x: x['has_code']):,}"]
for layer, items in ROWS:
    ticks.append(y); labels.append(layer); bold.append(True); y += .75
    lines.append(layer)
    for lab, kind, pred in items:
        v = count(lambda x: bool(pred(x)))
        ax.barh(y, v / N * 100, color=COLOR[kind], height=.68)
        ax.text(v / N * 100 + .8, y, f"{v / N:.1%} ({v:,})", va="center", fontsize=7.8, color=INK2)
        ticks.append(y); labels.append(lab); bold.append(False)
        lines.append(f"  {lab}: {v:,} ({v / N:.1%})")
        y += 1
    y += .3
ax.set_yticks(ticks)
ax.set_yticklabels(labels, fontsize=8.5)
for t, b in zip(ax.get_yticklabels(), bold):
    if b:
        t.set_fontweight("bold"); t.set_color(INK)
ax.tick_params(axis="y", length=0)
ax.invert_yaxis()
ax.set_xlim(0, 100)
ax.set_xlabel(f"% of bundles (of {N:,})")
ax.grid(axis="y", visible=False)
ax.legend(handles=[Patch(color=c, label=k) for k, c in COLOR.items()], frameon=False, fontsize=8, loc="lower right")
ax.set_title("What bundles do in each layer of the harness", loc="left")
save(fig, "f1_layers_overview")

changes = count(lambda x: x["override"] or x["off"] or x["on"] or x["replace"])
change_or_can = count(lambda x: x["override"] or x["off"] or x["on"] or x["replace"] or x["listen_change"])
lines += ["", f"changes what DSH ships (config or service): {changes:,} ({changes / N:.1%})",
          f"... or listens where it can change the result: {change_or_can:,} ({change_or_can / N:.1%})"]
report("f1_layers_overview", lines)
