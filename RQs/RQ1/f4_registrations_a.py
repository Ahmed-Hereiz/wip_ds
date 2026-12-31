"""Finding 4 -- what bundles add to DSH's services through registrations.

A registration is a call that adds an item to a list a DSH service owns, e.g. ctx.tools.register(tool),
ctx.slots.register(cell), ctx.webServer.register(route), ctx.systemPrompt.section(...), ctx.tools.guard(fn)
(layers.py: <official service>.<method> where the method registers, adds, defines, mounts, taps, or guards).
(a) bundles by the DSH service they register into
(b) the most common service.method calls
Output: out/f4_registrations.png/.pdf, out/f4_registrations.txt
"""

import collections as C
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import BLUE, INK2, report, save  # noqa: E402
import layers  # noqa: E402

F = layers.facts()
N = len(F)
code_n = sum(x["has_code"] for x in F.values())
by_svc = C.Counter(s for x in F.values() for s in {r.split(".")[0] for r in x["registers"]})
by_call = C.Counter(r for x in F.values() for r in x["registers"])
anyreg = sum(1 for x in F.values() if x["registers"])

fig, a = plt.subplots(figsize=(5.6, 4.4))
for ax, cnt, fmt, title in ((a, by_svc, "ctx.{}", ""),):
    top = cnt.most_common(14)
    y = np.arange(len(top))
    ax.barh(y, [v for _, v in top], color=BLUE, height=.62)
    for yy, (k, v) in zip(y, top):
        ax.text(v + 5, yy, f"{v:,} ({v / code_n:.0%})", va="center", fontsize=7.3, color=INK2)
    ax.set_yticks(y)
    ax.set_yticklabels([fmt.format(k) for k, _ in top], fontsize=8)
    ax.invert_yaxis()
    ax.set_xlim(0, top[0][1] * 1.3)
    ax.set_xlabel(f"bundles (of {code_n:,} with code)")
    ax.grid(axis="y", visible=False)
    ax.set_title(title, loc="left")
save(fig, "f4_registrations_a")

L = [f"bundles {N:,} | with code {code_n:,} | register into >= 1 DSH service {anyreg:,} ({anyreg / N:.1%})",
     f"DSH services registered into: {len(by_svc)}", "",
     "by service: " + ", ".join(f"{k} {v}" for k, v in by_svc.most_common(30)), "",
     "by call: " + ", ".join(f"{k} {v}" for k, v in by_call.most_common(40))]

