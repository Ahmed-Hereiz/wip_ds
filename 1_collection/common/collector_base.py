"""Shared machinery every collect_<ecosystem>.py script builds on.

Each ecosystem script only has to declare its ECOSYSTEM slug and a list of
Lead objects (its search queries, as given) -- everything else (running the
search, verifying secondary leads, validating generic leads, attributing
hits to the shared registry, exporting repo metrics) lives here once instead
of being copy-pasted seven times.

No cutoff-date filtering -- removed on request (each hit needed its own API
call just to check commit history against the cutoff, and that dominated
total run time at real scale). The full, unfiltered dataset is used instead.
"""

from __future__ import annotations

import csv
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from common import dashboard, github_client
from common.config import DEFAULT_CONTENT_ANCHOR, ecosystem_dir
from common.jsonutil import save_json
from common.logging_setup import banner, live_progress
from common.miner import merge_lead, mine
from common.registry import Registry
from common.schema_check import looks_like_marketplace, looks_like_plugin

LeadKind = Literal["primary", "secondary", "generic"]


@dataclass
class Lead:
    """One search query for one ecosystem.

    Each ecosystem is anchored on the file its DELIVERY requires -- the file a
    user must have in order to install the plugin. That is the catalog for
    Claude Code and GitHub Copilot, and the plugin manifest for Codex, Cursor,
    Kimi Code and OpenHands. See will_use.txt for the per-ecosystem evidence.

    kind="primary"   -> a hit's path IS the target file, no verification needed
    kind="secondary" -> a hit is a CANDIDATE repo; attributed only if
                         `verify_path` (or a list of candidate paths tried in
                         order) also exists in that repo (1 extra API call per
                         candidate path, stops at the first match)
    kind="generic"    -> a hit's path is unattributed until its content passes
                         `validate` ("marketplace" or "plugin"), since the
                         query itself is too broad to trust on path alone
    """

    qualifiers: str
    label: str
    kind: LeadKind
    anchor: str | tuple[str, ...] | None = None
    verify_path: str | list[str] | None = None
    validate: str | None = None
    content_anchor: str | None = DEFAULT_CONTENT_ANCHOR
    note: str = ""

    def __post_init__(self) -> None:
        if self.kind == "secondary" and not self.verify_path:
            raise ValueError(f"secondary lead {self.label!r} needs verify_path")
        if self.kind == "generic" and self.validate not in ("marketplace", "plugin"):
            raise ValueError(f"generic lead {self.label!r} needs validate='marketplace'|'plugin'")
        if isinstance(self.anchor, str):
            self.anchor = (self.anchor,)

    def matches_anchor(self, path: str) -> bool:
        """True if *path* IS the anchor file, rather than merely ending with it.

        GitHub's `filename:` matches a trailing path fragment, case-insensitively,
        so `filename:.plugin/plugin.json` also matches directories that merely END
        in `.plugin` -- ShareX/XerahS ships `src/desktop/plugins/Auto.Plugin/
        plugin.json`, a .NET assembly manifest with nothing to do with any agent
        ecosystem. Content validation did not catch it either: that file has
        `name`, `version` and `description`, so looks_like_plugin() accepted it.

        The fix is structural rather than heuristic. A path qualifies only when
        the anchor sits at the repository root or directly under a `/`, which
        makes `Auto.Plugin/plugin.json` fail while `skills/good-figure/.plugin/
        plugin.json` -- a genuine nested plugin -- still passes.

        Measured on the 2026-09-03 run: 63 of 67,558 hits (0.09%) fail this,
        across OpenHands (15), Claude Code (42) and Codex (6).
        """
        if not self.anchor:
            return True
        return any(path == a or path.endswith("/" + a) for a in self.anchor)


def run_leads(ecosystem: str, leads: list[Lead], registry: Registry) -> list[dict]:
    """Mine + attribute every lead for one ecosystem.

    Returns the merged (repo, path) hit list and also writes it to
    <ecosystem>_marketplace_all.json -- the full, unfiltered dataset.
    """
    out_dir = ecosystem_dir(ecosystem)
    banner(f"{ecosystem}: {len(leads)} lead(s)")

    attributed: dict[tuple[str, str], dict] = {}

    for lead in leads:
        logging.info("--- lead %r (%s): %s", lead.label, lead.kind, lead.qualifiers)
        if lead.note:
            logging.info("    note: %s", lead.note)

        mine(lead.qualifiers, out_dir, lead.label, lead.content_anchor, ecosystem=ecosystem)
        items = merge_lead(out_dir, lead.label)
        logging.info("lead %r: %d unique file hits from search", lead.label, len(items))

        kept_for_lead = 0
        off_anchor = 0
        for item in items:
            repo = item.get("repository") or {}
            full_name = repo.get("full_name")
            path = item.get("path")
            if not full_name or not path:
                continue

            # GitHub's filename: qualifier matches a trailing fragment, so a
            # directory merely ENDING in the anchor also matches. Reject those
            # before any other work -- see Lead.matches_anchor.
            if not lead.matches_anchor(path):
                off_anchor += 1
                continue

            if lead.kind == "primary":
                confirmed_path = path

            elif lead.kind == "secondary":
                candidates = [lead.verify_path] if isinstance(lead.verify_path, str) else lead.verify_path
                confirmed_path = next((p for p in candidates if registry.check_path_exists(full_name, p)), None)
                if confirmed_path is None:
                    continue

            else:  # generic
                text = github_client.get_file_text(full_name, path)
                validator = looks_like_marketplace if lead.validate == "marketplace" else looks_like_plugin
                if not validator(text):
                    continue
                confirmed_path = path

            registry.record_hit(full_name, ecosystem, confirmed_path, lead.kind)
            attributed[(full_name, confirmed_path)] = {
                "repo": full_name,
                "path": confirmed_path,
                "lead": lead.label,
                "kind": lead.kind,
            }
            kept_for_lead += 1

        if off_anchor:
            logging.info("lead %r: %d hit(s) rejected -- path ends with the anchor "
                         "but is not the anchor (e.g. Auto.Plugin/plugin.json)",
                         lead.label, off_anchor)
        logging.info("lead %r: %d hits attributed to %s after verification", lead.label, kept_for_lead, ecosystem)

    registry.save()
    result = list(attributed.values())
    save_json(result, out_dir / f"{ecosystem}_marketplace_all.json")
    logging.info("%s: %d unique (repo, path) hits total", ecosystem, len(result))
    return result


def check_known_seed(ecosystem: str, full_name: str, path: str, registry: Registry) -> dict | None:
    """Directly confirm one specific repo/path, bypassing search.

    For ecosystems where the real-world catalog is known by name but would be
    missed or mis-scored by the generic search leads (see OpenHands).
    """
    if registry.check_path_exists(full_name, path):
        registry.record_hit(full_name, ecosystem, path, "known_seed")
        registry.save()
        logging.info("known seed confirmed: %s/%s -> %s", ecosystem, full_name, path)
        return {"repo": full_name, "path": path, "lead": "known_seed", "kind": "known_seed"}
    logging.warning("known seed NOT found (may have moved): %s/%s -> %s", ecosystem, full_name, path)
    return None


_CSV_COLUMNS = [
    "repo_name",
    "marketplace_file_paths",
    "repo_id",
    "html_url",
    "description",
    "created_at",
    "updated_at",
    "pushed_at",
    "stars",
    "forks",
    "watchers",
    "open_issues",
    "language",
    "license",
    "topics",
    "size_kb",
    "archived",
    "disabled",
    "is_fork",
    "homepage",
    "default_branch",
    "api_status",
]


# Repo-metric fetches run concurrently. The ceiling is deliberately modest:
# five tokens allow ~25,000 REST requests/hour, and a sequential loop at
# ~200-400ms per round trip reaches only ~11,000/hour, so the phase is
# latency-bound rather than quota-bound and a small pool closes most of that
# gap. Pushing much higher trips GitHub's secondary (abuse-detection) limits,
# which cost more in enforced sleeps than the extra concurrency ever wins back.
METRICS_WORKERS = 10


def export_repo_metrics(ecosystem: str, hits: list[dict], registry: Registry) -> list[dict]:
    """One row per unique repo (fetched once, via the shared registry), with
    every marketplace path that repo was attributed under for this ecosystem.
    """
    out_dir = ecosystem_dir(ecosystem)
    repos = sorted({h["repo"] for h in hits})
    total = len(repos)
    dashboard.set_stage(ecosystem, "enriching (repo metrics)")

    # Group paths once instead of rescanning `hits` per repo -- that inner scan
    # was O(repos x hits), which at Claude Code's scale is ~1.5 billion
    # comparisons and dwarfs the network time it sits next to.
    paths_by_repo: dict[str, set[str]] = {}
    for h in hits:
        paths_by_repo.setdefault(h["repo"], set()).add(h["path"])

    def build(full_name: str) -> dict:
        metrics = registry.get_or_fetch_metrics(full_name)
        row = {
            "repo_name": full_name,
            "marketplace_file_paths": "|".join(sorted(paths_by_repo.get(full_name, ()))),
            "api_status": 200 if metrics else "unavailable",
        }
        if metrics:
            row.update({k: v for k, v in metrics.items() if k != "full_name"})
        return row

    by_name: dict[str, dict] = {}
    done = 0
    with ThreadPoolExecutor(max_workers=METRICS_WORKERS) as pool:
        futures = {pool.submit(build, name): name for name in repos}
        for fut in as_completed(futures):
            name = futures[fut]
            try:
                by_name[name] = fut.result()
            except Exception:
                # One repo must never sink the phase; record it as unavailable
                # exactly as a failed fetch would be, and keep going.
                logging.exception("metrics failed for %s", name)
                by_name[name] = {
                    "repo_name": name,
                    "marketplace_file_paths": "|".join(sorted(paths_by_repo.get(name, ()))),
                    "api_status": "unavailable",
                }
            done += 1
            live_progress(done, total, f"{ecosystem} repo metrics", ecosystem=ecosystem)

    # Restore deterministic (sorted) order -- completion order is arbitrary and
    # the output file should not change shape between runs.
    rows = [by_name[name] for name in repos]

    registry.save()
    save_json(rows, out_dir / f"{ecosystem}_repo_metrics.json")
    _export_csv(rows, out_dir / f"{ecosystem}_repo_metrics.csv")
    logging.info("%s: wrote repo metrics for %d unique repos", ecosystem, len(rows))
    return rows


def _export_csv(rows: list[dict], output_csv: Path) -> None:
    with open(output_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=_CSV_COLUMNS, extrasaction="ignore", restval="", quoting=csv.QUOTE_ALL)
        writer.writeheader()
        writer.writerows(rows)
