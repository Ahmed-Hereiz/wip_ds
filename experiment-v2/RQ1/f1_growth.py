"""Finding 1 -- growth of the ecosystem: npm packages, commit activity, created bundles (cumulative).

Population: common.population() (repos > 10 stars, one record per name), as every RQ1 finding.
(a) npm      bundles on npm, dated by their first npm version that declares dsh.bundle
             (a package published before DSH and turned into a bundle later counts from that version)
(b) commits  commits that change a file in a bundle's folder (every commit when the bundle is the repo
             root), in the cloned bundle repos (> 10 stars); repos carrying DSH's own history excluded
(c) bundles  bundles, dated by their repo's creation;
             repos created before DSH existed start the curve
(d) discussions  threads opened in the GitHub Discussions of deepseek-ai/deepseek-harness, where Issues are disabled
             (experiment/discussions crawl), and issues opened in the third-party bundle repositories created on or
             after DSH's first commit (data/issues.jsonl, fetch_issues.py)
"""

import sys
from pathlib import Path
import collections as C
import json
from datetime import timedelta

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import (DSH_FIRST_COMMIT, DSH_PUBLIC, END, INK2, PRELIM, PRIMARY, SECONDARY, excluded_repos, load, mann_kendall,
                    population, report, ROOT, save, when)


def cumulative(dates, start=DSH_FIRST_COMMIT, end=END):
    """Daily cumulative counts on [start, end]; dates before start make the starting value."""
    dates = sorted(d for d in dates if d <= end)
    base = sum(d < start for d in dates)
    per_day = C.Counter(d.date() for d in dates if d >= start)
    xs, ys, tot, day = [], [], base, start
    while day <= end:
        tot += per_day[day.date()]
        xs.append(day); ys.append(tot)
        day += timedelta(days=1)
    return xs, ys, base


def value_at(xs, ys, d):
    return next((y for x, y in zip(xs, ys) if x >= d), ys[-1])


# ---------------------------------------------------------------- (a) npm
P = population()
on = {r["name"] for r in load("npm.csv") if r["npm_status"] == "on_npm" and int(r["versions_with_dsh_bundle"] or 0) > 0} & set(P)
npm_dates = []
for line in open(PRELIM / "timelines.jsonl"):
    t = json.loads(line)
    if t["name"] in on:
        first = min((when(v["time"]) for v in t["versions"] if v["dsh_bundle"]), default=None)
        if first:
            npm_dates.append(first)

# ---------------------------------------------------------------- (b) commits
excl = excluded_repos()
repos = {r["repo"] for r in P.values()}
cm = [r for r in load("_commits_by_day.csv") if r["repo"] not in excl and r["repo"] in repos]
commit_bundle = [when(r["date"]) for r in cm if r["touches_bundle"] == "1"]
n_clone_repos = len({r["repo"] for r in cm})

# ---------------------------------------------------------------- (c) created bundles
B = list(P.values())
bundle_dates = [when(r["repo_created_at"]) for r in B if r["repo_created_at"]]
repo_dates = [when(d) for d in {r["repo"]: r["repo_created_at"] for r in B if r["repo_created_at"]}.values()]

# ---------------------------------------------------------------- (d) discussions
disc = [json.loads(l) for l in open(ROOT / "experiment" / "discussions" / "out" / "discussions.jsonl")]
disc_dates = [when(d["createdAt"]) for d in disc]
issue_dates = [when(i["createdAt"]) for l in open(Path(__file__).resolve().parent / "data" / "issues.jsonl")
               for i in json.loads(l)["issues"]]
n_issue_repos = sum("error" not in json.loads(l) for l in open(Path(__file__).resolve().parent / "data" / "issues.jsonl"))

# ---------------------------------------------------------------- figure
fig, axes = plt.subplots(1, 4, figsize=(16, 3.6), sharex=True)
k = mticker.FuncFormatter(lambda v, _: f"{v / 1000:g}k" if v >= 1000 else f"{v:.0f}")
series = {}


def panel(ax, title, lines):
    top = 0
    for label, dates, color in lines:
        xs, ys, base = cumulative(dates)
        series[(title, label)] = (xs, ys, base)
        ax.plot(xs, ys, color=color, lw=2, label=label)
        ax.annotate(f"{ys[-1]:,}", (xs[-1], ys[-1]), xytext=(3, 0), textcoords="offset points",
                    fontsize=8, color=color, va="center")
        top = max(top, ys[-1])
    ax.axvline(DSH_PUBLIC, color=INK2, lw=1, ls="--")
    ax.text(DSH_PUBLIC, top * .98, " DSH public\n (Aug 13)", color=INK2, fontsize=7.5, va="top")
    ax.set_title(title, loc="left")
    ax.yaxis.set_major_formatter(k)
    ax.set_ylim(0, top * 1.08)
    if len(lines) > 1:
        ax.legend(frameon=False, fontsize=7.5, loc="upper left", bbox_to_anchor=(0, .82))


panel(axes[0], "(a) Bundles published on npm", [("packages", npm_dates, PRIMARY)])
panel(axes[1], f"(b) Commits to bundles ({n_clone_repos:,} repos)", [("commits", commit_bundle, PRIMARY)])
panel(axes[2], "(c) Bundles created", [("bundles", bundle_dates, PRIMARY), ("repositories", repo_dates, SECONDARY)])
panel(axes[3], "(d) Discussions and issues", [("discussions (DSH repository)", disc_dates, PRIMARY),
                                              (f"issues ({n_issue_repos:,} third-party bundle repos)", issue_dates,
                                               SECONDARY)])
for ax in axes:
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.set_xlim(DSH_FIRST_COMMIT, END + timedelta(days=9))

save(fig, "f1_growth")
# ---------------------------------------------------------------- numbers
lines = ["Finding 1: growth (cumulative, Jun 10 - Oct 22, 2026)", ""]
last30 = END - timedelta(days=30)
for (title, label), (xs, ys, base) in series.items():
    pub = value_at(xs, ys, DSH_PUBLIC)
    m30 = value_at(xs, ys, last30)
    lines.append(f"{title} / {label}: total {ys[-1]:,} | before Jun 10 {base:,} | at Aug 13 {pub:,} "
                 f"({pub / ys[-1]:.1%}) | added since Aug 13 {ys[-1] - pub:,} ({(ys[-1] - pub) / ys[-1]:.1%}) | "
                 f"added in last 30 days {ys[-1] - m30:,} ({(ys[-1] - m30) / ys[-1]:.1%})")
weekly = C.Counter((d - DSH_PUBLIC).days // 7 for d in npm_dates if DSH_PUBLIC <= d <= END)
lines += ["", "npm packages per week after Aug 13: " + ", ".join(str(weekly[w]) for w in range(max(weekly) + 1))]
weekly = C.Counter((d - DSH_PUBLIC).days // 7 for d in bundle_dates if DSH_PUBLIC <= d <= END)
lines += ["bundles created per week after Aug 13: " + ", ".join(str(weekly[w]) for w in range(max(weekly) + 1))]

def weekly(dates):
    c = C.Counter((d - DSH_PUBLIC).days // 7 for d in dates if DSH_PUBLIC <= d < DSH_PUBLIC + timedelta(weeks=10))
    return [c[w] for w in range(10)]


owner_first = {}
for r in B:
    if r["repo_created_at"]:
        o, d = r["repo"].split("/")[0].lower(), when(r["repo_created_at"])
        owner_first[o] = min(owner_first.get(o, d), d)
lines += ["", "weekly series Aug 13 - Oct 22 (10 weeks): Mann-Kendall test and Sen's slope"]
for k, ds in [("npm packages", npm_dates), ("commits touching bundles", commit_bundle), ("bundles created", bundle_dates),
              ("new developers (first repo)", list(owner_first.values())), ("discussions (DSH repository)", disc_dates),
              ("issues (third-party bundle repos)", issue_dates)]:
    y = weekly(ds)
    s_, z, p, slope = mann_kendall(y)
    lines.append(f"  {k:34s} {' '.join(f'{v:5d}' for v in y)} | S={s_} z={z:.2f} p={p:.3f} | Sen {slope:+.1f}/week")
report("f1_growth", lines)

# who opens the issues of third-party bundle repos (until END)
iss = [(json.loads(l)["repo"], i) for l in open(Path(__file__).resolve().parent / "data" / "issues.jsonl")
       for i in json.loads(l)["issues"] if when(i["createdAt"]) <= END]
by_owner = sum(1 for r, i in iss if (i["author"] or "").lower() == r.split("/")[0].lower())
by_bot = sum(1 for r, i in iss if (i["author"] or "") == "github-actions" or (i["author"] or "").endswith("[bot]"))
aug = DSH_PUBLIC.replace(month=8, day=31)
others = [when(i["createdAt"]) for r, i in iss if (i["author"] or "").lower() not in (r.split("/")[0].lower(), "github-actions")]
report("f1_growth", lines + ["", f"issues until END {len(iss):,} | by the repo owner {by_owner:,} ({by_owner / len(iss):.1%}) | "
                                f"by github-actions/bots {by_bot:,} | by other users {len(others):,} "
                                f"(end of August {sum(d <= aug for d in others):,}) | repos with an issue "
                                f"{len({r for r, _ in iss}):,} | issue authors {len({i['author'] for _, i in iss}):,}"])
