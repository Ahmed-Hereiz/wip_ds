# Replication package

Data collection ends on October 22, 2026. The bug reports run to October 25, 2026.

## Layout

| Folder | Content |
|---|---|
| `1_collection`, `2_extraction` | Scripts that search GitHub, read npm, and clone the repositories |
| `data` | The studied bundles (repository, path, commit) and their npm downloads |
| `RQs/lib` | Shared code that reads bundle patches and source code, and builds the snapshots |
| `prelim` | Version timelines and the list of repositories left out of commit counts |
| `RQs/RQ0` | Growth of the ecosystem |
| `RQs/RQ1` | How bundles change the harness |
| `RQs/RQ2` | Dependencies |
| `RQs/RQ3` | Bugs, codebooks, and labels |
| `results` | The figures and numbers of the results, named by research question |

Each `out` folder holds the numbers and figures of its scripts.

## Running the scripts

The scripts need Python 3 with `matplotlib`, `numpy`, `scipy`, `pyyaml` and `requests`, and
`f3_lag.py` needs Node.js.

These run with the files in this package: `RQ0`, and in `RQ2` the dependency, outside npm and
import mismatch scripts (`f1` to `f4`), and `RQ1/f9_regs_events_quick.py`.

The other `RQ1` and `RQ2` scripts read files of the studied repositories. Collect them first:

1. Clone the repositories with `2_extraction/4_clones.py`.
2. Run `RQs/lib/b1_official_trees.py`, then `RQs/lib/b2_snapshot.py`.
3. Run the `scan_*.py` scripts of `RQ1` and `RQ2`.

The `RQ3` scripts need the text of the discussions and issues. The coded labels are in
`RQs/RQ3/*/coding/coded.jsonl`.

## What is not included

We do not redistribute the studied repositories or the text of their issues and discussions,
as they belong to their authors. Files here keep only dates, names and counts from them, and
authors of commits and issues are replaced by random identifiers unless they own a studied
repository. `data/bundles.csv` gives the repository and commit of each bundle.

The bug labels were produced with an LLM.
