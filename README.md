# Replication package

Data collection ends on October 22, 2026. The bug reports run to October 25, 2026.

## Layout

| Folder | Content |
|---|---|
| `1_collection`, `2_extraction` | Scripts that search GitHub, read npm, and clone the repositories |
| `data` | The studied bundles (repository, path, commit) and their npm downloads |
| `RQs/RQ0` | Growth of the ecosystem |
| `RQs/RQ1` | How bundles change the harness |
| `RQs/RQ2` | Dependencies |
| `RQs/RQ3` | Bugs, codebooks, and labels |
| `results` | The figures and numbers of the results, named by research question |

Each `out` folder holds the numbers and figures of its scripts.

## What is not included

We do not redistribute the studied repositories, the raw npm records, or the text of the
issues and discussions, as they belong to their authors. `data/bundles.csv` gives the
repository and commit of each bundle, and the scripts in `1_collection` and `2_extraction`
collect the rest again. Collecting needs your own GitHub token.

The bug labels were produced with an LLM.
