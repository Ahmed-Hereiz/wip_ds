"""Native vs spillover: is a candidate an ecosystem, or a file people add?

A repository is NATIVE to an ecosystem if it publishes that ecosystem's
manifest or catalog and appears in NO other ecosystem's set. A population that
is entirely spillover is not an ecosystem -- it is a file added to a repository
that was built for something else.

This is the test that disqualified Grok Build. Of 24 repositories declaring a
Grok manifest, 19 also published for other platforms; removing those and xAI's
own catalog left 4 repositories across 3 owners, and all 21 entries in the
official catalog were vendor integrations. The rule has to be applied uniformly
or the exclusion looks selective, so it runs for every ecosystem, every time.

Counts of DISTINCT OWNERS matter as much as counts of repositories: two
repositories from one account are one author's work, not a community.

Reads only the shared registry, which already records membership in every
ecosystem a repository was attributed to. No API calls.
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path

from common.config import SHARED_DIR
from common.jsonutil import save_json
from common.registry import Registry


def compute(registry: Registry) -> dict:
    """Per-ecosystem native/spillover breakdown, from registry membership."""
    by_eco: dict[str, set[str]] = {}
    for repo, entry in registry.repos.items():
        for eco in (entry.get("ecosystems") or {}):
            by_eco.setdefault(eco, set()).add(repo)

    report: dict[str, dict] = {}
    for eco, repos in by_eco.items():
        native = {
            r for r in repos
            if not any(r in other for name, other in by_eco.items() if name != eco)
        }
        owners_all = {r.split("/")[0] for r in repos}
        owners_native = {r.split("/")[0] for r in native}

        report[eco] = {
            "repos": len(repos),
            "native": len(native),
            "native_pct": round(100 * len(native) / len(repos), 1) if repos else 0.0,
            "spillover": len(repos) - len(native),
            "owners_all": len(owners_all),
            "owners_native": len(owners_native),
            "native_repos": sorted(native),
        }
    return report


def write(report: dict, out_dir: Path | None = None) -> Path:
    out_dir = out_dir or SHARED_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    save_json(report, out_dir / "native_vs_spillover.json")

    csv_path = out_dir / "native_vs_spillover.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        w.writerow(["ecosystem", "repos", "native", "native_pct",
                    "spillover", "owners_all", "owners_native"])
        for eco, d in sorted(report.items(), key=lambda x: -x[1]["repos"]):
            w.writerow([eco, d["repos"], d["native"], d["native_pct"],
                        d["spillover"], d["owners_all"], d["owners_native"]])
    return csv_path


def log_table(report: dict) -> None:
    logging.info("%-16s %7s %8s %9s %9s %8s", "ecosystem", "repos", "native",
                 "%native", "spillover", "owners")
    logging.info("%s", "-" * 62)
    for eco, d in sorted(report.items(), key=lambda x: -x[1]["repos"]):
        logging.info("%-16s %7d %8d %8.1f%% %9d %8d", eco, d["repos"],
                     d["native"], d["native_pct"], d["spillover"],
                     d["owners_native"])
    logging.info("")
    logging.info("A population that is almost entirely spillover is not an "
                 "ecosystem. Apply the same rule that excluded Grok Build, or "
                 "the exclusion is selective.")


def run(registry: Registry) -> dict:
    report = compute(registry)
    path = write(report)
    log_table(report)
    logging.info("native/spillover written to %s", path)
    return report
