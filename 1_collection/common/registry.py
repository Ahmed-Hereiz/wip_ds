"""Cross-ecosystem shared repo registry.

Several ecosystem query leads can legitimately land on the same repo (e.g.
GitHub Copilot's fallback chain includes `.claude-plugin/marketplace.json`,
the same path Claude Code searches as its primary lead; OpenHands and
Copilot both check `.plugin/marketplace.json`). Rather than silently
deduping that overlap away -- or worse, re-fetching repo metadata once per
ecosystem that happens to hit the same repo -- every collector routes
through this single on-disk registry:

  - repo metadata (stars, forks, license, ...) is fetched AT MOST ONCE per
    repo for the whole run, no matter how many ecosystems/leads hit it
  - path-existence checks (used by "secondary" leads) are cached the same way
  - which ecosystem(s)/path(s) found a given repo is recorded explicitly, so
    genuine cross-ecosystem overlap stays visible instead of disappearing

Persisted under output/_shared/ so it survives across collector runs and
across the whole orchestrated collect.py pass.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

from common import github_client
from common.config import SHARED_DIR
from common.jsonutil import atomic_save_json, read_json

REGISTRY_PATH = SHARED_DIR / "repo_registry.json"

# Autosave on a TIME budget, not a mutation count. At Claude Code's scale
# (30k+ repos) a count-based autosave (every N mutations) re-serializes the
# WHOLE registry to disk over and over, and that serialization gets more
# expensive every time as the dict grows -- effectively O(n^2) over the
# course of one run. A time-based interval bounds how much unsaved work a
# crash could lose (a few seconds' worth of cheap-to-redo API calls) without
# the cost scaling with how large the registry has already gotten. Every
# stage in collector_base.py also calls save() explicitly when it finishes,
# so this interval is purely a crash-safety net, not the only save path.
_AUTOSAVE_INTERVAL_SECONDS = 5.0


class Registry:
    def __init__(self, path: Path = REGISTRY_PATH):
        self.path = path
        self.repos: dict[str, dict[str, Any]] = {}
        self._last_save = 0.0
        # Reentrant: save() is reached both directly and via _touch() from
        # inside already-locked mutators. The metrics phase drives this from a
        # thread pool, so `self.repos` must never be serialised while another
        # thread is inserting into it -- json.dump over a dict that grows
        # mid-iteration raises "dictionary changed size during iteration" and
        # aborts the run after hours of fetching.
        self._lock = threading.RLock()
        self._load()

    # ------------------------------------------------------------- persist --
    def _load(self) -> None:
        if self.path.exists():
            try:
                self.repos = read_json(self.path)
            except Exception:
                logging.warning("Could not parse %s, starting a fresh registry", self.path)
                self.repos = {}

    def save(self) -> None:
        # Snapshot under the lock, serialise outside it: json.dump on a large
        # registry takes seconds, and holding the lock for that would serialise
        # every worker thread behind each autosave.
        with self._lock:
            snapshot = dict(self.repos)
            self._last_save = time.monotonic()
        atomic_save_json(snapshot, self.path)

    def _touch(self) -> None:
        with self._lock:
            due = time.monotonic() - self._last_save >= _AUTOSAVE_INTERVAL_SECONDS
        if due:
            self.save()

    def _entry(self, full_name: str) -> dict[str, Any]:
        with self._lock:
            return self.repos.setdefault(
                full_name,
                {
                    "metrics": None,
                    "metrics_fetched": False,
                    "ecosystems": {},  # ecosystem -> [{"path", "kind"}]
                },
            )

    # ------------------------------------------------------------- hits -----
    def record_hit(self, full_name: str, ecosystem: str, path: str, kind: str) -> None:
        entry = self._entry(full_name)
        with self._lock:
            leads = entry["ecosystems"].setdefault(ecosystem, [])
            new = not any(l["path"] == path for l in leads)
            if new:
                leads.append({"path": path, "kind": kind})
        if new:
            self._touch()

    # ------------------------------------------------------- path checks ----
    def check_path_exists(self, full_name: str, path: str) -> bool:
        entry = self._entry(full_name)
        with self._lock:
            cache = entry.setdefault("_path_exists_cache", {})
            if path in cache:
                return cache[path]
        # Network call OUTSIDE the lock, or one slow request blocks every thread.
        exists = github_client.path_exists(full_name, path)
        with self._lock:
            cache[path] = exists
        self._touch()
        return exists

    # --------------------------------------------------------- repo metrics -
    def get_or_fetch_metrics(self, full_name: str) -> dict | None:
        entry = self._entry(full_name)
        with self._lock:
            if entry["metrics_fetched"]:
                return entry["metrics"]
        # Network call OUTSIDE the lock. Two threads asking for the same repo
        # would both fetch, which wastes one request but cannot corrupt state --
        # far cheaper than holding the lock across every HTTP round trip.
        data = github_client.get_repo(full_name)
        metrics = _slim_repo(data) if data else None
        with self._lock:
            entry["metrics"] = metrics
            entry["metrics_fetched"] = True
        self._touch()
        return metrics

    # ------------------------------------------------------------- queries --
    def repos_for_ecosystem(self, ecosystem: str) -> list[str]:
        return [name for name, e in self.repos.items() if ecosystem in e.get("ecosystems", {})]

    def overlap_report(self) -> dict[str, list[str]]:
        """repo -> list of ecosystems, restricted to repos hit by more than one."""
        out = {}
        for name, entry in self.repos.items():
            ecos = sorted(entry.get("ecosystems", {}).keys())
            if len(ecos) > 1:
                out[name] = ecos
        return out


def _slim_repo(data: dict) -> dict:
    """Keep only the fields the later filter/enrichment stages actually use."""
    topics = data.get("topics", [])
    return {
        "repo_id": data.get("id", 0),
        "full_name": data.get("full_name", ""),
        "html_url": data.get("html_url", ""),
        "description": (data.get("description") or "").replace("\n", " ").replace("\r", " "),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
        "pushed_at": data.get("pushed_at", ""),
        "stars": data.get("stargazers_count", 0),
        "forks": data.get("forks_count", 0),
        "watchers": data.get("watchers_count", 0),
        "open_issues": data.get("open_issues_count", 0),
        "language": data.get("language", ""),
        "license": (data.get("license") or {}).get("spdx_id", ""),
        "topics": "|".join(topics) if isinstance(topics, list) else "",
        "size_kb": data.get("size", 0),
        "archived": data.get("archived", False),
        "disabled": data.get("disabled", False),
        "is_fork": data.get("fork", False),
        "homepage": data.get("homepage", "") or "",
        "default_branch": data.get("default_branch", ""),
    }
