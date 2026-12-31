"""Finding 5 -- how do developers split their customizations into bundles?

Population: repositories with > 10 stars that hold at least one bundle of common.population(); every bundle of
those repositories counts once per (repository, name), fixtures/examples excluded.
Repository kinds, from where the bundle package.json files sit:
  standalone      one bundle, at the root: the repository is the bundle
  monorepo        a bundle at the root and more bundles in subfolders
  collection      2+ bundles, all in subfolders (theme packs, plugin families)
  side folder     one bundle in a subfolder of a repository that is something else
For repositories with 2+ bundles: released together = all their bundles carry the same version; same dependencies =
all their bundles declare the same official peers (or all none); patch rows and code per bundle show their size.
Comparison: 72.1% of Claude Code marketplaces host a single plugin (our Claude Code paper).
"""

import collections as C
import statistics
import sys
from pathlib import Path

import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import INK2, PRIMARY, bundles, population, report, save

pop = population()
repos = {r["repo"] for r in pop.values()}
by = C.defaultdict(dict)
for r in bundles():
    if r["repo"] in repos:
        by[r["repo"]].setdefault(r["name"], r)
by = {k: list(v.values()) for k, v in by.items()}
stars = {k: int(v[0]["repo_stars"]) for k, v in by.items()}
NB = sum(len(v) for v in by.values())

KINDS = [("standalone", "one bundle at the root"), ("monorepo", "root bundle + bundles in subfolders"),
         ("collection", "2+ bundles, all in subfolders"), ("side folder", "one bundle inside another project")]


def kind(rs):
    if any(r["path_kind"] == "root" for r in rs):
        return "standalone" if len(rs) == 1 else "monorepo"
    return "collection" if len(rs) > 1 else "side folder"


kinds = {k: kind(v) for k, v in by.items()}
n_repos = C.Counter(kinds.values())
n_bundles = C.Counter()
for k, v in by.items():
    n_bundles[kinds[k]] += len(v)
multi = {k: v for k, v in by.items() if len(v) > 1}
lockstep = {k for k, v in multi.items() if len({r["version"] for r in v}) == 1 and v[0]["version"]}
same_deps = {k for k, v in multi.items() if len({r["peer_official"] for r in v}) == 1}


def size(rs):
    return statistics.median(int(r["rows_inserted"] or 0) for r in rs)


# ---------------------------------------------------------------- figure
fig, a = plt.subplots(figsize=(6.5, 4.2))
BINS = [("1", 1, 1), ("2", 2, 2), ("3-5", 3, 5), ("6-10", 6, 10), ("11+", 11, 10 ** 9)]
counts = [sum(lo <= len(v) <= hi for v in by.values()) for _, lo, hi in BINS]
held = [sum(len(v) for v in by.values() if lo <= len(v) <= hi) for _, lo, hi in BINS]
a.bar([x for x, _, _ in BINS], counts, color=PRIMARY, width=.65)
for i, (c, h) in enumerate(zip(counts, held)):
    a.text(i, c, f"{c:,} ({c / len(by):.1%})\n{h:,} bundles", ha="center", va="bottom", fontsize=7.5, color=INK2)
a.set_ylim(0, max(counts) * 1.2)
a.set_xlabel("bundles in the repository")
a.set_ylabel("repositories")
a.grid(axis="x", visible=False)
a.set_title(f"Bundles per repository ({len(by):,} repositories, {NB:,} bundles)", loc="left")
save(fig, "f5_bundles_per_repo")

# ---------------------------------------------------------------- numbers
big = sorted(by.items(), key=lambda kv: -len(kv[1]))[:10]
lines = ["Finding 5: bundles per repository (repos > 10 stars)", "",
         f"{NB:,} bundles in {len(by):,} repositories | mean {NB / len(by):.2f}",
         "bundles per repo: " + ", ".join(f"{x}: {c:,} ({c / len(by):.1%}, {h:,} bundles)" for (x, _, _), c, h in zip(BINS, counts, held)),
         f"single bundle: {counts[0] / len(by):.1%} of repos (Claude Code marketplaces hosting a single plugin: 72.1%)",
         f"repos with 2+ bundles: {len(multi):,} ({len(multi) / len(by):.1%}) hold {sum(map(len, multi.values())):,} bundles "
         f"({sum(map(len, multi.values())) / NB:.1%})",
         f"top 10 repos hold {sum(len(v) for _, v in big[:10]) / NB:.1%} of bundles; largest: "
         + ", ".join(f"{k} {len(v)}" for k, v in big[:8]), ""]
for k, _ in KINDS:
    st = sorted(stars[r] for r in kinds if kinds[r] == k)
    lines.append(f"{k:12s} {n_repos[k]:5,} repos ({n_repos[k] / len(by):5.1%}) | {n_bundles[k]:5,} bundles "
                 f"({n_bundles[k] / NB:5.1%}) | median stars {statistics.median(st) if st else 0:.0f}")
lines += ["", f"multi-bundle repos released together (same version): {len(lockstep):,} ({len(lockstep) / len(multi):.1%})",
          f"multi-bundle repos with the same official peers: {len(same_deps):,} ({len(same_deps) / len(multi):.1%})",
          f"median patch rows per bundle: single-bundle repos {size([v[0] for v in by.values() if len(v) == 1]):.0f} | "
          f"multi-bundle repos {size([r for v in multi.values() for r in v]):.0f}",
          f"bundles with code: single {sum(v[0]['has_code'] == 'True' for v in by.values() if len(v) == 1) / (len(by) - len(multi)):.1%} | "
          f"multi {sum(r['has_code'] == 'True' for v in multi.values() for r in v) / sum(map(len, multi.values())):.1%}"]
report("f5_bundles_per_repo", lines)
