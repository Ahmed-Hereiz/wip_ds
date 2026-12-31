"""DeepSeek Harness (DSH) third-party plugin discovery.

ANCHOR: a package.json that declares a DSH bundle.

    "dsh" "bundle" "patch" filename:package.json

Why this file. A DSH plugin is distributed as an npm package whose
package.json declares `dsh.bundle`; the docs state that a package without it
"still installs, but only as a plain dependency: dsh plugin prints a warning
and activates no layer".

    docs: https://github.com/deepseek-ai/deepseek-harness/blob/main/docs/user/develop/basic/publish.md
    Ctrl+F: `dsh.bundle` / `only as a plain dependency`

The search is a text match (the three words anywhere in a package.json), so
every hit is confirmed by parsing the JSON and requiring `dsh.bundle.patch`
(a string or a list of files; the filename `cordis.patch.yml` is only a
convention). On a 1,000-hit sample (2026-10-21) 963 passed.

Three populations are kept apart in the output, not merged:
  - third-party bundles: the study population;
  - official copies: packages named `@deepseek-ai/*` (DeepSeek's own bundles,
    copied into other repos), plus the deepseek-ai/deepseek-harness repo;
  - not a bundle: the three words appear but `dsh.bundle` does not.

Repo metrics are fetched only for repos with at least one third-party bundle.

Run:
    python collect_dsh.py              # resumes from whatever is already on disk
    python collect_dsh.py --restart    # wipes output/ and starts from zero
On sail use ./run_sail.sh (see that file).
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import shutil
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from common.collector_base import Lead, export_repo_metrics, run_leads
from common.config import LOG_DIR, OUTPUT_DIR, ecosystem_dir
from common.jsonutil import read_json, save_json
from common.logging_setup import banner, configure_logging
from common.miner import merge_lead
from common.registry import Registry

ECOSYSTEM = "dsh"
OFFICIAL_REPO = "deepseek-ai/deepseek-harness"
OFFICIAL_SCOPE = "@deepseek-ai/"
FETCH_WORKERS = 16

LEADS = [
    Lead(
        qualifiers='"dsh" "bundle" "patch" filename:package.json',
        label="dsh_bundle_package_json",
        anchor="package.json",
        kind="primary",
        note="text match; every hit is confirmed by parsing dsh.bundle below (~11.7k files, splits on the name prefix)",
    ),
]


def _raw_url(item: dict) -> str:
    """raw.githubusercontent URL at the exact commit the search indexed (no API quota)."""
    return item["html_url"].replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/", 1)


def _bundle_patch(manifest: dict):
    dsh = manifest.get("dsh")
    if not isinstance(dsh, dict):
        return None
    bundle = dsh.get("bundle")
    if not isinstance(bundle, dict):
        return None
    patch = bundle.get("patch")
    if isinstance(patch, str) and patch.strip():
        return [patch]
    if isinstance(patch, list) and patch and all(isinstance(p, str) for p in patch):
        return patch
    return None


def _check(item: dict) -> dict:
    repo = item["repository"]["full_name"]
    row = {"repo": repo, "path": item["path"], "html_url": item["html_url"], "fetch": "ok"}
    try:
        text = urllib.request.urlopen(_raw_url(item), timeout=30).read().decode("utf-8", errors="replace")
        manifest = json.loads(text)
    except Exception as e:  # unreadable or not JSON: kept, labelled, never silently dropped
        row.update(fetch=type(e).__name__, population="unreadable")
        return row
    if not isinstance(manifest, dict):
        row.update(fetch="not_an_object", population="unreadable")
        return row

    name = manifest.get("name") if isinstance(manifest.get("name"), str) else ""
    dsh = manifest.get("dsh") if isinstance(manifest.get("dsh"), dict) else {}
    engines = manifest.get("engines") if isinstance(manifest.get("engines"), dict) else {}
    patch = _bundle_patch(manifest)

    if patch is None:
        population = "not_a_bundle"
    elif repo.lower() == OFFICIAL_REPO or name.startswith(OFFICIAL_SCOPE):
        population = "official_copy"
    else:
        population = "third_party"

    row.update(
        population=population,
        name=name,
        version=manifest.get("version") if isinstance(manifest.get("version"), str) else "",
        private=bool(manifest.get("private")),
        bundle_patch="|".join(patch or []),
        dsh_keys="|".join(sorted(dsh)),
        has_client="client" in dsh,
        has_profile="profile" in dsh,
        engines_dsh=engines.get("dsh", "") if isinstance(engines.get("dsh", ""), str) else "",
        manifest=manifest,
    )
    return row


def validate(ecosystem: str) -> list[dict]:
    """Fetch and classify every search hit. Resumable: rows already checked are reused."""
    out_dir = ecosystem_dir(ecosystem)
    items = [i for i in merge_lead(out_dir, LEADS[0].label) if LEADS[0].matches_anchor(i.get("path", ""))]
    cache_path = out_dir / f"{ecosystem}_package_json_checked.json"
    cached = {r["html_url"]: r for r in read_json(cache_path)} if cache_path.exists() else {}
    todo = [i for i in items if i["html_url"] not in cached or cached[i["html_url"]]["fetch"] != "ok"]
    logging.info("validate: %d hits, %d already checked, %d to fetch", len(items), len(items) - len(todo), len(todo))

    done, t0, every = 0, time.monotonic(), max(100, len(todo) // 40)
    seen = Counter(r["population"] for r in cached.values() if r.get("fetch") == "ok")
    with ThreadPoolExecutor(FETCH_WORKERS) as pool:
        for row in pool.map(_check, todo):
            cached[row["html_url"]] = row
            seen[row["population"]] += 1
            done += 1
            if done % every == 0 or done == len(todo):
                elapsed = time.monotonic() - t0
                left = elapsed * (len(todo) - done) / done
                logging.info(
                    "[validate] %s/%s (%4.1f%%) | third-party %s | official copies %s | not a bundle %s | "
                    "unreadable %s | %.0f/s | ~%s left",
                    f"{done:,}", f"{len(todo):,}", 100 * done / len(todo), f"{seen['third_party']:,}",
                    f"{seen['official_copy']:,}", f"{seen['not_a_bundle']:,}", f"{seen['unreadable']:,}",
                    done / elapsed if elapsed else 0, _fmt(left),
                )
            if done % 500 == 0:
                save_json(list(cached.values()), cache_path)

    rows = [cached[i["html_url"]] for i in items if i["html_url"] in cached]
    save_json(rows, cache_path)

    # Flat CSV without the full manifest, for quick inspection.
    cols = ["population", "repo", "path", "name", "version", "private", "bundle_patch",
            "dsh_keys", "has_client", "has_profile", "engines_dsh", "fetch", "html_url"]
    with open(out_dir / f"{ecosystem}_package_json_checked.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", quoting=csv.QUOTE_ALL)
        w.writeheader()
        w.writerows(rows)
    return rows


def _fmt(s: float) -> str:
    s = int(s)
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s"


def summarize(rows: list[dict]) -> dict:
    pop = Counter(r["population"] for r in rows)
    repos = {p: len({r["repo"] for r in rows if r["population"] == p}) for p in pop}
    tp = [r for r in rows if r["population"] == "third_party"]
    summary = {
        "files_by_population": dict(pop),
        "repos_by_population": repos,
        "third_party_repos": len({r["repo"] for r in tp}),
        "third_party_bundles": len(tp),
        "third_party_with_client": sum(r["has_client"] for r in tp),
        "third_party_with_engines_dsh": sum(bool(r["engines_dsh"]) for r in tp),
        "profiles_seen": sum(bool(r.get("has_profile")) for r in rows),
    }
    return summary


def _stars_table(metrics: list[dict]) -> dict:
    stars = [int(m.get("stars") or 0) for m in metrics if m.get("api_status") == 200]
    return {f">{t}": sum(s > t for s in stars) for t in (0, 10, 50, 100)}


def _report(summary: dict, elapsed: float) -> None:
    files, repos = summary["files_by_population"], summary["repos_by_population"]
    lines = [
        f"{'':<22}{'files':>10}{'repos':>10}",
        *(f"{p:<22}{files.get(p, 0):>10,}{repos.get(p, 0):>10,}"
          for p in ("third_party", "official_copy", "not_a_bundle", "unreadable")),
        "",
        f"third-party bundles with a UI part (dsh.client): {summary['third_party_with_client']:,}",
        f"third-party bundles declaring engines.dsh:      {summary['third_party_with_engines_dsh']:,}",
        f"user profiles (dsh.profile) seen:               {summary['profiles_seen']:,}",
        "third-party repos by stars: " + "  ".join(f"{k}: {v:,}" for k, v in summary.get("third_party_repos_by_stars", {}).items()),
        f"total time: {_fmt(elapsed)}",
    ]
    banner("SUMMARY")
    for line in lines:
        logging.info(line)


def collect(registry: Registry | None = None) -> dict:
    t_start = time.monotonic()
    registry = registry or Registry()
    out_dir = ecosystem_dir(ECOSYSTEM)

    banner("STAGE 1/3  mining GitHub code search  (one query, split by package-name prefix)")
    t = time.monotonic()
    run_leads(ECOSYSTEM, LEADS, registry)
    logging.info("stage 1 finished in %s", _fmt(time.monotonic() - t))

    banner("STAGE 2/3  validating every package.json  (downloads from raw.githubusercontent, no API quota)")
    t = time.monotonic()
    rows = validate(ECOSYSTEM)
    summary = summarize(rows)
    logging.info("stage 2 finished in %s", _fmt(time.monotonic() - t))

    tp_hits = [{"repo": r["repo"], "path": r["path"]} for r in rows if r["population"] == "third_party"]
    save_json(tp_hits, out_dir / f"{ECOSYSTEM}_third_party_bundles.json")

    banner(f"STAGE 3/3  repo metrics for {summary['third_party_repos']:,} third-party repos  (1 API call each)")
    t = time.monotonic()
    metrics = export_repo_metrics(ECOSYSTEM, tp_hits, registry)
    summary["third_party_repos_by_stars"] = _stars_table(metrics)
    logging.info("stage 3 finished in %s", _fmt(time.monotonic() - t))

    save_json(summary, out_dir / f"{ECOSYSTEM}_summary.json")
    _report(summary, time.monotonic() - t_start)
    logging.info("outputs in %s", out_dir)
    return summary


def _restart() -> None:
    """Start from zero: wipe every output (search pages, checks, metrics, registry),
    and keep the previous log under a dated name instead of appending to it."""
    if OUTPUT_DIR.exists():
        shutil.rmtree(OUTPUT_DIR)
    log = LOG_DIR / f"collect_{ECOSYSTEM}.log"
    if log.exists():
        log.rename(LOG_DIR / f"collect_{ECOSYSTEM}.{datetime.now():%Y%m%d-%H%M%S}.log")
    (OUTPUT_DIR / "_shared").mkdir(parents=True, exist_ok=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--restart", action="store_true", help="wipe output/ and start from zero")
    args = ap.parse_args()
    if args.restart:
        _restart()
    configure_logging(f"collect_{ECOSYSTEM}")
    if args.restart:
        logging.info("--restart: previous output wiped, previous log kept with a date suffix")
    collect()
