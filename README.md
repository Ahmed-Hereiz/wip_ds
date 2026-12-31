# Replication package

Data collection ends on October 22, 2026. The bug reports run to October 25, 2026.

## Layout

| Folder | Content |
|---|---|
| `1_collection`, `2_extraction` | Scripts that search GitHub, read npm, and clone the repositories |
| `data` | The studied bundles (repository, path, commit) and their npm downloads |
| `results` | The figures and numbers of the results, named by research question |
| `experiment-v2/RQ1` | RQ0: growth of the ecosystem |
| `experiment-v3/RQ1` | RQ1: how bundles change the harness |
| `experiment-v2/RQ2`, `experiment-v3/RQ2` | RQ2: dependencies |
| `experiment-v2/RQ3` | RQ3: bugs, codebooks, and labels |

Each `out` folder holds the numbers and figures of its scripts.

## What is not included

We do not redistribute the studied repositories, the raw npm records, or the text of the
issues and discussions, as they belong to their authors. `data/bundles.csv` gives the
repository and commit of each bundle, and the scripts in `1_collection` and `2_extraction`
collect the rest again. Collecting needs your own GitHub token.

The bug labels were produced with an LLM.
