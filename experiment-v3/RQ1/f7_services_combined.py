"""Services figure for the paper: (a) the DSH services most bundles use (layers.facts, as in f3_services.py),
(b) the services bundles replace and what the replacement does, (c) how the bundle replaces the service
(both from the code reading in human-checks/service_replacements, as in f7_service_replacements.py; copies of DSH's
code and replacements limited to the bundle's own scope are left out).
Output: out/f7_services_combined.png/.pdf"""

import collections as C
import contextlib
import io
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0]))
from common import BLUE, INK2, SKY  # noqa: E402
with contextlib.redirect_stdout(io.StringIO()):
    import layers  # noqa: E402

F = layers.facts()
code_n = sum(x["has_code"] for x in F.values())
use = C.Counter(s for x in F.values() for s in x["use"])
D = HERE.parents[1] / "human-checks" / "service_replacements"
R = [e for f in sorted(D.glob("out_*.json")) for e in json.load(open(f)) if e["purpose"] != "other"]
PURPOSE = [("different_backend", "other\nbackend"), ("extend_behavior", "DSH's\n+ more"),
           ("different_algorithm", "other\nlogic"), ("different_surface", "another\nsurface"),
           ("restrict_behavior", "DSH's\n+ limits")]
HOW = [("extends_official_class", "extends DSH's class"), ("own_class_same_name", "own class,\nDSH's name"),
       ("wraps_official (delegates to DSH's)", "wraps DSH's code")]

fig = plt.figure(figsize=(15, 6.2))
gs = fig.add_gridspec(1, 3, width_ratios=[1, 1.25, .7], wspace=.55)
a, b, c = (fig.add_subplot(gs[0, i]) for i in range(3))

top = use.most_common(15)
y = np.arange(len(top))
a.barh(y, [v for _, v in top], color=SKY, height=.62)
for yy, (s, v) in zip(y, top):
    a.text(v + 6, yy, f"{v:,}", va="center", fontsize=7.5, color=INK2)
a.set_yticks(y)
a.set_yticklabels([f"ctx.{s}" for s, _ in top], fontsize=8)
a.invert_yaxis()
a.set_xlim(0, top[0][1] * 1.2)
a.set_xlabel("bundles")
a.grid(axis="y", visible=False)
a.set_title("(a) Most used services", loc="left")

cnt = C.Counter((e["service"], e["purpose"]) for e in R)
svc = [s for s, _ in C.Counter(e["service"] for e in R).most_common()]
M = np.array([[cnt[(s, p)] for p, _ in PURPOSE] for s in svc])
b.imshow(np.where(M > 0, M, np.nan), cmap="Blues", vmin=0, vmax=M.max() * 1.15, aspect="auto")
for yy in range(len(svc)):
    for x in range(len(PURPOSE)):
        if M[yy, x]:
            b.text(x, yy, str(M[yy, x]), ha="center", va="center", fontsize=7.5, color="white" if M[yy, x] >= 4 else INK2)
b.set_xticks(range(len(PURPOSE)))
b.set_xticklabels([l for _, l in PURPOSE], fontsize=7.8)
b.xaxis.tick_top()
b.set_yticks(range(len(svc)))
b.set_yticklabels([f"ctx.{s}" for s in svc], fontsize=7.8)
b.set_xticks(np.arange(-.5, len(PURPOSE)), minor=True)
b.set_yticks(np.arange(-.5, len(svc)), minor=True)
b.grid(which="minor", color="white", linewidth=1.2)
b.grid(which="major", visible=False)
b.tick_params(which="both", length=0)
b.set_title("(b) Services replaced and what the replacement does", loc="left", pad=30)

h = C.Counter(e["how"] for e in R)
yb = np.arange(len(HOW))
c.barh(yb, [h[k] for k, _ in HOW], color=BLUE, height=.4)
for yy, (k, _) in zip(yb, HOW):
    c.text(h[k] + .5, yy, str(h[k]), va="center", fontsize=8, color=INK2)
c.set_yticks(yb)
c.set_yticklabels([l for _, l in HOW], fontsize=8)
c.invert_yaxis()
c.set_ylim(len(HOW) - .5, -.5)
c.set_xlim(0, max(h.values()) * 1.3)
c.set_xlabel("replacements")
c.grid(axis="y", visible=False)
c.set_title("(c) How it is replaced", loc="left")
for ext in ("png", "pdf"):
    fig.savefig(HERE / "out" / f"f7_services_combined.{ext}", dpi=200, bbox_inches="tight")
print("wrote out/f7_services_combined.png |", len(R), "replacements")
