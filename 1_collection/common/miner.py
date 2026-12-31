"""Divide-and-conquer GitHub Code Search, generalized from the proven algorithm in
../../plugins/wip-software_for_agents/1_collection/data_mining.py.

Same core idea, unchanged:
  - GitHub Code Search only lets you page through the first 1,000 results
    (10 pages x 100/page) of any single query, even if total_count is higher.
  - So: run the query. If total_count <= MAX_RESULTS_PER_QUERY, page it out
    fully. If it's bigger, split the query by appending one more character of
    a content anchor (default: the literal text `"name": "`, present in every
    target schema in scope) and recurse -- each split query covers a strict
    subset, so recursing narrows total_count until every bucket fits.
  - Every page is written to disk as soon as it's fetched and skipped on a
    later run if already present, so a killed run resumes for free.

The only generalization versus the original: it's parameterized by the query
qualifiers, the output directory, and a label (so one ecosystem can run
several distinct leads -- e.g. Kimi's primary + two secondary searches --
without their raw pages colliding on disk).
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from common import dashboard, github_client
from common.config import ALPHANUM, MAX_GITHUB_PAGES, MAX_RESULTS_PER_QUERY, PER_PAGE
from common.jsonutil import atomic_save_json, read_json, save_json
from common.logging_setup import live_progress

_DONE_FLUSH_INTERVAL_SECONDS = 5.0


def _fmt_secs(s: float) -> str:
    s = int(s)
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s"


def _phrase(s: str) -> str:
    """Wrap *s* as a GitHub Code Search exact-phrase term, escaping inner quotes."""
    return '"' + s.replace('"', '\\"') + '"'


def _safe_label(prefix: str) -> str:
    return "".join(c if c.isalnum() else f"0x{ord(c):02x}" for c in prefix) or "root"


def _pages_needed(total: int) -> int:
    return max(1, min(MAX_GITHUB_PAGES, -(-total // PER_PAGE)))


def _done_path(out_dir: Path, label: str) -> Path:
    return Path(out_dir) / "raw" / f"{label}_done.json"


def _totals_path(out_dir: Path, label: str) -> Path:
    return Path(out_dir) / "raw" / f"{label}_totals.json"


def _load_done(out_dir: Path, label: str) -> set[str]:
    """Prefixes CONFIRMED fully resolved -- every page written, or (for a
    split node) every child confirmed done. A prefix in this set is skipped
    entirely on the next run: no file existence checks, no cached-page
    reads, nothing -- not just "fast", genuinely zero work for that whole
    subtree. Lives inside raw_dir so --restart's raw/ wipe clears it too.

    Caveat: this marks a prefix done for THIS mining session. If you want to
    re-mine later specifically to catch NEW repos that started matching a
    query that used to return 0 (a genuine incremental re-crawl), the done
    set needs clearing too -- delete raw/<label>_done.json, or --restart.
    """
    path = _done_path(out_dir, label)
    if path.exists():
        try:
            return set(read_json(path))
        except Exception:
            return set()
    return set()


def _load_totals(out_dir: Path, label: str) -> dict[str, int]:
    """prefix -> total_count, for EVERY prefix ever visited, leaf or split.

    Why this exists (found by profiling a real resume, not guessed): a leaf
    prefix (total <= 700) gets its page1 saved to disk, so re-checking it is
    a local file read. A SPLIT prefix (total > 700) never gets a page1 file
    at all -- there's nothing to paginate, only children to recurse into --
    so without this index, re-discovering "yes, this prefix still needs to
    split" costs one live API call EVERY time the tree is re-walked, forever,
    no matter how complete the leaf-level cache already is. Profiling a real
    resumed Claude Code run showed 87% of wall-clock time was time.sleep()
    inside exactly these calls (rate-limit pacing/backoff). This index turns
    "is prefix X a leaf or does it split" into a dict lookup once known.
    """
    path = _totals_path(out_dir, label)
    if path.exists():
        try:
            return read_json(path)
        except Exception:
            return {}
    return {}


def mine(
    qualifiers: str, out_dir: Path, label: str, content_anchor: str | None, ecosystem: str | None = None
) -> None:
    """Run one query lead to completion, writing raw search-result pages under
    <out_dir>/raw/<label>_<prefix>_page_<n>.json. Resumable: existing pages are
    reused, not re-fetched.

    *ecosystem*, if given, routes progress to that ecosystem's row on the
    live dashboard (collect.py's multi-ecosystem run) instead of drawing an
    independent progress line -- see logging_setup.live_progress.
    """
    raw_dir = Path(out_dir) / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    done = _load_done(out_dir, label)
    if "" in done:
        logging.info("[%s] already fully mined (completion marker present) -- skipping entirely", label)
        if ecosystem:
            dashboard.set_stage(ecosystem, f"mining: {label} (already complete)")
        return

    if ecosystem:
        dashboard.set_stage(ecosystem, f"mining: {label}")

    totals = _load_totals(out_dir, label)
    _last_done_flush = [time.monotonic()]
    _last_totals_flush = [time.monotonic()]

    def mark_done(prefix: str, *, force_flush: bool = False) -> None:
        done.add(prefix)
        now = time.monotonic()
        if force_flush or now - _last_done_flush[0] >= _DONE_FLUSH_INTERVAL_SECONDS:
            atomic_save_json(sorted(done), _done_path(out_dir, label))
            _last_done_flush[0] = now

    def record_total(prefix: str, total: int, *, force_flush: bool = False) -> None:
        totals[prefix] = total
        now = time.monotonic()
        if force_flush or now - _last_totals_flush[0] >= _DONE_FLUSH_INTERVAL_SECONDS:
            atomic_save_json(totals, _totals_path(out_dir, label))
            _last_totals_flush[0] = now

    def build_query(prefix: str) -> str:
        if not content_anchor:
            return qualifiers
        return f"{qualifiers} {_phrase(content_anchor + prefix)}"

    def save_path(prefix: str, page: int) -> Path:
        return raw_dir / f"{label}_{_safe_label(prefix)}_page_{page}.json"

    # Running counters so the log shows real progress even though the search
    # tree's total size isn't known upfront (that's the nature of recursive
    # splitting) -- "how many files has this lead found so far" is the number
    # that actually matters to a human watching the run.
    stats = {"queries": 0, "files": 0, "buckets_split": 0, "target": 0, "t0": time.monotonic()}
    seen_urls: set[str] = set()

    def count(items) -> None:
        """Count UNIQUE files: one package.json can contain several \"name\" fields
        and so land in more than one prefix bucket."""
        for it in items or ():
            u = it.get("url")
            if u and u not in seen_urls:
                seen_urls.add(u)
        stats["files"] = len(seen_urls)

    def status() -> str:
        """One-glance progress: unique files against the root total, queries, time."""
        elapsed = time.monotonic() - stats["t0"]
        target, files = stats["target"], stats["files"]
        pct = f" ({100 * files / target:4.1f}%)" if target else ""
        eta = ""
        if target and files and files < target:
            eta = f" | ~{_fmt_secs(elapsed * (target - files) / files)} left"
        return (f"collected {files:,}/{target:,} files{pct} | {stats['queries']} queries | "
                f"{_fmt_secs(elapsed)} elapsed{eta}")

    def fetch_page1_content(prefix: str, page1_path: Path) -> dict:
        """Actually fetch page1's full content (items included) -- only
        called once we know it's genuinely needed (a leaf, not a split
        node). Cache hit = local read, cache miss = the one live call this
        prefix truly requires.
        """
        if page1_path.exists():
            return read_json(page1_path)
        data = github_client.search_code(build_query(prefix))
        stats["queries"] += 1
        return data

    def fetch_and_split(prefix: str, given_total: int | None = None, given_page1: dict | None = None) -> None:
        if prefix in done:
            return

        page1_path = save_path(prefix, 1)
        page1_data = given_page1

        # Determine `total` as cheaply as possible -- prefer anything
        # already known (from the parent's lookup, or our persisted totals
        # index) over ever touching page1 content. This is what makes split
        # nodes cheap to revisit: they have no page1 file on disk (nothing
        # to paginate), so without the totals index every revisit would cost
        # a live call just to relearn "yes, still needs splitting".
        if given_total is not None:
            total = given_total
        elif prefix in totals:
            total = totals[prefix]
        elif page1_data is not None:
            total = page1_data.get("total_count", 0)
        elif page1_path.exists():
            page1_data = read_json(page1_path)
            total = page1_data.get("total_count", 0)
        else:
            page1_data = github_client.search_code(build_query(prefix))
            stats["queries"] += 1
            total = page1_data.get("total_count", 0)

        record_total(prefix, total)

        if total == 0:
            logging.debug("[%s] prefix=%r -> 0 results", label, prefix)
            mark_done(prefix)
            return

        if prefix == "":
            stats["target"] = total
            logging.info("[mine] search reports %s matching files in total", f"{total:,}")
        what = (f"leaf, {_pages_needed(total)} page(s)" if total <= MAX_RESULTS_PER_QUERY
                else f"too big (> {MAX_RESULTS_PER_QUERY}), splitting into {len(ALPHANUM)}")
        logging.info("[mine] name prefix %-16s %6s files -> %s", repr(prefix), f"{total:,}", what)

        if total <= MAX_RESULTS_PER_QUERY:
            # A leaf -- this is the one case that genuinely needs page1's
            # real content (items, not just the count), so fetch it now if
            # we don't have it yet (e.g. total came from the totals index).
            if page1_data is None:
                page1_data = fetch_page1_content(prefix, page1_path)
            pages_needed = _pages_needed(total)
            if page1_path.exists():
                count(page1_data.get("items", []))
            elif page1_data.get("items"):
                save_json(page1_data, page1_path)
                count(page1_data["items"])
                logging.debug("[%s] prefix=%r saved page 1/%d (%d items)", label, prefix, pages_needed, len(page1_data["items"]))
            if ecosystem:
                live_progress(1, pages_needed, f"mining: {label} prefix={prefix!r}", ecosystem=ecosystem)

            # Only probe up to pages_needed (derived from total_count), not
            # blindly up to MAX_GITHUB_PAGES: fetching one page beyond the
            # known total just to confirm "yes, that's really the end" would
            # cost a real API call EVERY time this prefix is revisited on a
            # resumed run, since an empty page was never worth persisting to
            # disk as a "confirmed empty" marker. Trusting total_count here
            # makes a fully-cached prefix truly free to re-run.
            for page in range(2, pages_needed + 1):
                p_path = save_path(prefix, page)
                if p_path.exists():
                    existing = read_json(p_path)
                    if existing.get("items"):
                        count(existing["items"])
                        logging.debug("[%s] skipping cached %s", label, p_path.name)
                        continue
                    p_path.unlink()

                data = github_client.search_code(build_query(prefix), page=page)
                stats["queries"] += 1
                if not data.get("items"):
                    break

                save_json(data, p_path)
                count(data["items"])
                logging.debug(
                    "[%s] prefix=%r saved page %d/%d (%d items)",
                    label, prefix, page, pages_needed, len(data["items"]),
                )
                if ecosystem:
                    live_progress(page, pages_needed, f"mining: {label} prefix={prefix!r}", ecosystem=ecosystem)
            mark_done(prefix)
            logging.info("[mine]   done %-14s %s", repr(prefix), status())
            return

        if not content_anchor:
            logging.warning(
                "[%s] %d results but this lead has no content anchor to shard by -- "
                "truncating to the first %d results (GitHub's hard cap).",
                label,
                total,
                MAX_RESULTS_PER_QUERY,
            )
            if page1_data is None:
                page1_data = fetch_page1_content(prefix, page1_path)
            if page1_path.exists():
                count(page1_data.get("items", []))
            elif page1_data.get("items"):
                save_json(page1_data, page1_path)
                count(page1_data["items"])
            for page in range(2, MAX_GITHUB_PAGES + 1):
                p_path = save_path(prefix, page)
                if p_path.exists():
                    existing = read_json(p_path)
                    count(existing.get("items", []))
                    continue
                data = github_client.search_code(build_query(prefix), page=page)
                stats["queries"] += 1
                if not data.get("items"):
                    break
                save_json(data, p_path)
                count(data["items"])
            mark_done(prefix)
            return

        stats["buckets_split"] += 1
        logging.debug("[%s] prefix=%r splitting on %r", label, prefix, ALPHANUM)
        if ecosystem:
            dashboard.set_stage(ecosystem, f"mining: {label} splitting {prefix!r}")
        nonzero_children = 0
        for i, char in enumerate(ALPHANUM, 1):
            current = prefix + char

            # Already confirmed fully resolved on a prior run -- skip
            # entirely, not even a cached-page read, let alone a live query.
            if current in done:
                nonzero_children += 1
                live_progress(
                    i, len(ALPHANUM),
                    f"[{label}] prefix={prefix!r} ({nonzero_children} chars had hits, {stats['files']} files so far)",
                    ecosystem=ecosystem,
                )
                continue

            # Known from a prior visit (this run or a previous one)? Then
            # the split-vs-leaf decision is free -- no file read, no live
            # call -- and if it turns out to split further, fetch_and_split
            # never touches page1 content for it at all.
            child_page1 = None
            if current in totals:
                child_total = totals[current]
            else:
                child_page1_path = save_path(current, 1)
                if child_page1_path.exists():
                    child_page1 = read_json(child_page1_path)
                else:
                    child_page1 = github_client.search_code(build_query(current))
                    stats["queries"] += 1
                child_total = child_page1.get("total_count", 0)
                record_total(current, child_total)

            live_progress(
                i, len(ALPHANUM),
                f"[{label}] prefix={prefix!r} ({nonzero_children} chars had hits, {stats['files']} files so far)",
                ecosystem=ecosystem,
            )
            if child_total == 0:
                mark_done(current)
                continue
            nonzero_children += 1
            fetch_and_split(current, given_total=child_total, given_page1=child_page1)

        mark_done(prefix)

    fetch_and_split(prefix="")
    # Whichever branch handled the root, guarantee its completion is on disk
    # before returning -- this is the single flag a resumed run checks to
    # skip the entire lead instantly, so it can't be left to the periodic
    # timer.
    mark_done("", force_flush=True)
    atomic_save_json(totals, _totals_path(out_dir, label))
    logging.info(
        "[mine] finished: %s unique files | %d search queries this run | %d bucket(s) split | %s",
        f"{stats['files']:,}", stats["queries"], stats["buckets_split"], _fmt_secs(time.monotonic() - stats["t0"]),
    )


def merge_lead(out_dir: Path, label: str) -> list[dict]:
    """Dedup (by item['url']) every raw page written for one lead, same logic
    as merge_marketplace.py / merge_plugins.py in the original pipeline.
    """
    raw_dir = Path(out_dir) / "raw"
    merged: dict[str, dict] = {}
    for json_file in sorted(raw_dir.glob(f"{label}_*_page_*.json")):
        data = read_json(json_file)
        for item in data.get("items", []):
            url = item.get("url")
            if url and url not in merged:
                merged[url] = item
    return list(merged.values())
