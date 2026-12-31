"""Finding 3 -- do bundles fall behind what they depend on? Technical and opportunity lag, weekly.

Measures from Decan, Mens and Onsori Delicheh (JSS 206, 2023), as in extend-plugins/RQ3/lag_comparison.py,
computed per dependency edge (bundle -> target) with both sides moving:

  dependent    every third-party bundle on npm; at each week end its newest npm version published so far
               (if that version still declares dsh.bundle), with its run-time ranges
               (dependencies + peerDependencies; a name in both keeps the peer range)
  resolved     the highest version of the target, published by then, that the range accepts (node semver);
               *, x, latest and an empty range resolve to the highest version. Rules per target:
                 official  DSH's own compatibility rule (dsh-app-boot: includePrerelease), and every
                           version counts, since the DSH line is rc/alpha only -- so >=0.1.0-rc.6 reaches
                           0.2.1-rc.3, while ^0.1.0-rc.6 (a caret on 0.x locks the minor) stops at 0.1.x
                 others    npm's default rule, and the highest stable version (prereleases only if the
                           target has no stable version yet)
  highest      the highest version of the target published by then (as above)
  technical lag    time between the resolved version's release and the highest version's release
  opportunity lag  time since the first version above the resolved one was released, i.e. how long an
                   update outside the range has been available
  Both are 0 for an up-to-date edge. Non-semver ranges (workspace:, file:, link:, git URLs) are left out.

Targets, as in f1: official (@deepseek-ai/*), another bundle (a name in the bundle dataset), npm library.
Reads data/npm_registry.jsonl (fetch_registry.py), semver_resolve.js (node + semver from the DSH sandbox).
"""

import collections as C
import json
import os
import statistics as st
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import DATA, DSH_PUBLIC, END, GREEN, INK2, PRIMARY, VERMILION, bundles, report, save

HERE = Path(__file__).parent
SEMVER = Path.home() / "dsh-sandbox/app/node_modules"
ANY = {"*", "", "x", "X", "latest"}
KINDS = [("official", "official DSH packages", VERMILION), ("bundle", "other bundles", PRIMARY),
         ("library", "npm libraries", GREEN)]


def when(s):
    return datetime.fromisoformat(s.replace("Z", "")[:19]) if s else None


reg = {}
for line in open(DATA / "npm_registry.jsonl"):
    d = json.loads(line)
    reg[d["name"]] = d
dataset_names = {r["name"] for r in bundles()}
dependents = {n: d for n, d in reg.items() if not d.get("missing") and any("deps" in v for v in d["versions"].values())}


def kind(t):
    return "official" if t.startswith("@deepseek-ai/") else "bundle" if t in dataset_names else "library"


# ---------------------------------------------------------------- weekly snapshots of each dependent
WEEKS = []
t = DSH_PUBLIC + timedelta(days=(6 - DSH_PUBLIC.weekday()) % 7, hours=23, minutes=59)   # first Sunday
while t < END:
    WEEKS.append(t)
    t += timedelta(days=7)
WEEKS.append(END)

timeline = {}   # dependent -> [(time, version record)] by time
for n, d in dependents.items():
    timeline[n] = sorted(((when(v["time"]), v) for v in d["versions"].values() if v.get("time")), key=lambda x: x[0])


def at(n, t):
    last = None
    for tm, v in timeline[n]:
        if tm > t:
            break
        last = v
    return last if last and last.get("bundle") else None


pairs = sorted({(tg, r.strip()) for n in dependents for _, v in timeline[n] if v.get("bundle")
                for tg, r in v.get("deps", {}).items() if tg != n})
targets = sorted({tg for tg, _ in pairs if tg in reg and not reg[tg].get("missing")})

# ---------------------------------------------------------------- npm's rules, via node semver
payload = {"versions": {tg: list(reg[tg]["versions"]) for tg in targets},
           "pairs": [[tg, r, kind(tg) == "official"] for tg, r in pairs if tg in reg and not reg[tg].get("missing") and r not in ANY]}
res = json.loads(subprocess.run(["node", str(HERE / "semver_resolve.js")], input=json.dumps(payload), capture_output=True,
                                text=True, check=True, env={**os.environ, "NODE_PATH": str(SEMVER)}).stdout)
order = res["order"]
sat = {(tg, r): s for (tg, r, _), s in zip(payload["pairs"], res["sat"])}
vtime = {tg: [when(reg[tg]["versions"][v].get("time")) for v in order[tg]] for tg in targets}
pre = {tg: ["-" in v.split("+")[0] for v in order[tg]] for tg in targets}

hi_cache = {}


def highest(tg, t):
    key = (tg, t)
    if key not in hi_cache:
        cand = [i for i, tm in enumerate(vtime[tg]) if tm and tm <= t]
        stable = [] if kind(tg) == "official" else [i for i in cand if not pre[tg][i]]
        hi_cache[key] = (max(stable or cand) if cand else None, stable or cand)
    return hi_cache[key]


def lag(tg, r, t):
    """(technical, opportunity) in days, 'skip' for a non-semver range, None if nothing resolves yet."""
    if tg not in order:
        return "skip"
    hi, cand = highest(tg, t)
    if hi is None:
        return None
    if r in ANY:
        return 0.0, 0.0
    s = sat.get((tg, r))
    if s is None:
        return "skip"
    ok = [i for i in s if vtime[tg][i] and vtime[tg][i] <= t]
    if not ok:
        return None
    rv = max(ok)
    if rv >= hi:
        return 0.0, 0.0
    tech = max(0.0, (vtime[tg][hi] - vtime[tg][rv]).total_seconds() / 86400)
    first_newer = min(vtime[tg][i] for i in cand if i > rv)
    return tech, max(0.0, (t - first_newer).total_seconds() / 86400)


def style(r):
    r = r.strip()
    if r in ANY:
        return "any (*)"
    if r.startswith(("workspace:", "file:", "link:", "git", "http", "npm:", "github:")) or "/" in r:
        return "non-semver"
    if r.startswith("^"):
        return "^ prerelease" if "-" in r else "^"
    if r.startswith("~"):
        return "~"
    if r.startswith(">"):
        return ">="
    return "exact" if r[:1].isdigit() else "other"


# ---------------------------------------------------------------- series
series = {k: [] for k, _, _ in KINDS}
skipped, unresolved = C.Counter(), C.Counter()
final = []   # edges at the last snapshot
for t in WEEKS:
    vals = {k: ([], []) for k, _, _ in KINDS}
    for n in dependents:
        v = at(n, t)
        if not v:
            continue
        for tg, r in v.get("deps", {}).items():
            if tg == n:
                continue
            r = r.strip()
            out = lag(tg, r, t)
            k = kind(tg)
            if out == "skip":
                skipped[k] += t == END
                continue
            if out is None:
                unresolved[k] += t == END
                continue
            vals[k][0].append(out[0]); vals[k][1].append(out[1])
            if t == END:
                final.append((n, tg, k, r, out[0], out[1]))
    for k, _, _ in KINDS:
        tech, opp = vals[k]
        row = {"t": t, "n": len(tech), "outdated": sum(x > 0 for x in tech) / len(tech) if tech else 0}
        late = [(a, b) for a, b in zip(tech, opp) if a > 0]          # outdated edges only
        for name, xs in (("tech", tech), ("opp", opp), ("tech_out", [a for a, _ in late]), ("opp_out", [b for _, b in late])):
            if xs:
                q = st.quantiles(xs, n=4) if len(xs) > 1 else [xs[0]] * 3
                row[name] = (st.median(xs), st.mean(xs), q[0], q[2])
        series[k].append(row)

# ---------------------------------------------------------------- figure
MINOR = datetime(2026, 9, 28, 12, 36)   # dsh-v0.2.0-rc.1: the 0.1 -> 0.2 bump every ^0.1.x range rejects
fig, axes = plt.subplots(1, 3, figsize=(15, 4.4))
for k, label, color in KINDS:
    rows = [r for r in series[k] if r["n"]]
    xs = [r["t"] for r in rows]
    axes[0].plot(xs, [r["outdated"] * 100 for r in rows], color=color, lw=2.2, marker="o", ms=3.5,
                 label=f"{label} ({rows[-1]['n']:,} edges)")
    for ax, m in ((axes[1], "tech_out"), (axes[2], "opp_out")):
        rr = [r for r in rows if m in r]
        ax.fill_between([r["t"] for r in rr], [max(r[m][2], .5) for r in rr], [max(r[m][3], .5) for r in rr],
                        color=color, alpha=.15, lw=0)
        ax.plot([r["t"] for r in rr], [max(r[m][0], .5) for r in rr], color=color, lw=2.2, marker="o", ms=3.5)
for ax, title, ylabel in ((axes[0], "(a) Dependency edges that are outdated", "% of edges"),
                          (axes[1], "(b) Technical lag of the outdated edges", "days (log scale)"),
                          (axes[2], "(c) Opportunity lag of the outdated edges", "days (log scale)")):
    ax.axvline(MINOR, color=INK2, lw=1, ls="--")
    ax.set_title(title, loc="left")
    ax.set_ylabel(ylabel)
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.set_xlim(WEEKS[0] - timedelta(days=3), END + timedelta(days=3))
axes[0].set_ylim(0, 100)
axes[0].text(MINOR, 70, " DSH 0.2.0-rc.1\n (Sep 28)", fontsize=8, color=INK2, va="top")
axes[0].legend(frameon=False, fontsize=8.5, loc="upper left")
for ax in axes[1:]:
    ax.set_yscale("log")
    ax.set_ylim(.5, 3000)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.text(.99, .02, "line = median, band = 25-75%", transform=ax.transAxes, ha="right", fontsize=7.5, color=INK2)
save(fig, "f3_lag")

# ---------------------------------------------------------------- numbers
lines = ["Finding 3: technical and opportunity lag of bundles (npm), weekly; days", ""]
for k, label, _ in KINDS:
    last = series[k][-1]
    lines.append(f"{label}: {last['n']:,} edges on Oct 22 | outdated {last['outdated']:.1%} | "
                 f"technical median {last['tech'][0]:.1f} mean {last['tech'][1]:.1f} | "
                 f"opportunity median {last['opp'][0]:.1f} mean {last['opp'][1]:.1f} | "
                 f"left out: non-semver range {skipped[k]:,}, nothing resolves {unresolved[k]:,}")
    out = [x for x in final if x[2] == k and x[4] > 0]
    if out:
        lines.append(f"  outdated edges only: technical median {st.median([x[4] for x in out]):.1f}, "
                     f"opportunity median {st.median([x[5] for x in out]):.1f}")
lines += ["", "weekly (median technical / opportunity, outdated share):"]
for k, label, _ in KINDS:
    lines.append(f"  {label}: " + "; ".join(f"{r['t']:%m-%d} {r['tech'][0]:.0f}/{r['opp'][0]:.0f} {r['outdated']:.0%}"
                                            for r in series[k] if r["n"]))
lines += ["", "official edges on Oct 22 by range style: style | edges | outdated | median technical (outdated only)"]
by = C.defaultdict(list)
for x in final:
    if x[2] == "official":
        by[style(x[3])].append(x)
for s_, xs in sorted(by.items(), key=lambda kv: -len(kv[1])):
    out = [x[4] for x in xs if x[4] > 0]
    lines.append(f"  {s_}: {len(xs):,} | {len(out) / len(xs):.1%} | {st.median(out) if out else 0:.1f}")
tops = C.Counter((x[1], x[3]) for x in final if x[2] == "official" and x[4] > 0).most_common(8)
lines += ["", "most common outdated official ranges: " + ", ".join(f"{tg} {r} ({c})" for (tg, r), c in tops)]
report("f3_lag", lines)
