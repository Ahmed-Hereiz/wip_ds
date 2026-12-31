"""Shared paths, data loading and figure style for all findings (experiment/RQn/fN_*.py, one script per finding).

Each RQ script imports this file via `sys.path`; its outputs go to `out/` next to the script that runs."""

import csv
import sys
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
ROOT = HERE.parent
DATA = ROOT / "data"
PRELIM = ROOT / "prelim"
OUT = Path(sys.argv[0]).resolve().parent / "out"
OUT.mkdir(exist_ok=True)

# Study window: DSH's first commit (private development) to the end of collection.
DSH_FIRST_COMMIT = datetime(2026, 6, 10)
DSH_PUBLIC = datetime(2026, 8, 13)
END = datetime(2026, 10, 22, 23, 59)

# Paper palette (color_palettes.html): Wong (2011) + grey as the 7th category.
BLUE, ORANGE, SKY, GREEN, VERMILION, PURPLE, GREY = "#0072B2", "#E69F00", "#56B4E9", "#009E73", "#D55E00", "#CC79A7", "#BBBBBB"
S = [BLUE, ORANGE, SKY, GREEN, VERMILION, PURPLE, GREY]   # categorical order
PRIMARY, SECONDARY, CONTEXT = BLUE, VERMILION, GREY       # own data / overlay on the same data / background
INK, INK2, MUTED, GRID, SURF = "#000000", "#444444", "#888888", "#e6e6e6", "#ffffff"
plt.rcParams.update({"figure.facecolor": SURF, "axes.facecolor": SURF, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": .6,
                     "axes.spines.top": False, "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10,
                     "axes.titleweight": "bold", "axes.titlecolor": INK, "axes.axisbelow": True})


def load(name):
    with open(DATA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def bundles():
    """Third-party bundles without test fixtures and examples."""
    return [r for r in load("bundles.csv") if r["path_kind"] != "fixture_or_example"]


def excluded_repos():
    """Clones that carry DSH's own git history (their commits are DeepSeek's, not the plugin's)."""
    return {l.strip().replace("__", "/") for l in open(PRELIM / "repos_with_dsh_history.txt") if l.strip()}


def when(s):
    return datetime.fromisoformat(s.replace("Z", "")[:19])


def save(fig, name, note=""):
    if note:
        fig.text(.01, .01, note, fontsize=7, color=MUTED, va="bottom")
    fig.tight_layout(rect=(0, .02 + .035 * (note.count("\n") + 1) if note else 0, 1, 1))
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=200)
    plt.close(fig)
    print("wrote", OUT / f"{name}.png")


def report(name, lines):
    (OUT / f"{name}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def population(rows=None):
    """The RQ population: bundles in repositories with > 10 stars, fixtures/examples excluded, one record per
    name (the most-starred copy)."""
    pop = {}
    for r in sorted(rows or bundles(), key=lambda r: -int(r["repo_stars"] or 0)):
        if int(r["repo_stars"] or 0) > 10:
            pop.setdefault(r["name"], r)
    return pop


def mann_kendall(y):
    """Mann-Kendall trend test (normal approximation, no tie correction) and Sen's slope of a series."""
    import itertools as it
    import statistics
    from scipy.stats import norm
    n = len(y)
    s = sum((y[j] > y[i]) - (y[j] < y[i]) for i, j in it.combinations(range(n), 2))
    var = n * (n - 1) * (2 * n + 5) / 18
    z = (s - (s > 0) + (s < 0)) / var ** .5 if s else 0.0
    slope = statistics.median((y[j] - y[i]) / (j - i) for i, j in it.combinations(range(n), 2))
    return s, z, 2 * (1 - norm.cdf(abs(z))), slope
