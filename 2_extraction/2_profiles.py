#!/usr/bin/env python3
"""Stage 2 -- data/profiles.csv: one row per public DSH profile (the downstream side).

A profile is a package.json declaring `dsh.profile` (validated by
1_collection/collect_dsh_profiles.py): `dsh.profile.bundles` is the ORDERED list
of bundles a user boots, `dependencies` says where each out-of-tree bundle comes
from. The collection already linked every entry to the bundle dataset by package
name; this stage folds those entries into one row per profile and adds the
profile's own patch layer.

The user patch layer. "`cordis.patch.yml` -- the user's own patch layer, applied
after every bundle layer" (docs/user/develop/basic/publish.md). It sits beside the
profile's package.json; when committed it is fetched at the same commit and
summarised like a bundle patch (overrides of official rows, MCP servers, ...).

A second table, data/profile_entries.csv, has one row per (profile, bundle entry):
its position in the list, how it is pinned, and which repos of the bundle dataset
hold a bundle of that name. It is the join table for co-installation and pins.
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from common.patch import summarize_patch
from common.util import (OUT, JsonlAppender, Progress, banner, blob_sha, collection_file, data_path, http_get,
                         load_config, load_patch, raw_url, read_jsonl, setup_logging, write_csv)

STAGE = 2
STAGE_DIR = OUT / "2_profiles"
CONTEXT = [  # where a committed profile lives, by path; first match wins
    ("devcontainer", re.compile(r"(^|/)\.devcontainer/", re.I)),
    ("dotfiles", re.compile(r"(^|/)(\.config|dotfiles?|home|nix|\.dsh)(/|$)", re.I)),
    ("test_or_example", re.compile(r"(^|/)(tests?|fixtures?|examples?|samples?|templates?|e2e)(/|$)", re.I)),
    ("eval", re.compile(r"(^|/)(evals?|bench(mark)?s?|harbor)(/|$)", re.I)),
    ("app_asset", re.compile(r"(^|/)(assets?|resources?|app|apps|desktop|electron)(/|$)", re.I)),
]

COLUMNS = [
    "profile_id", "repo", "path", "dir", "commit", "html_url", "file_name", "context",
    "name", "private", "also_bundle", "profile_keys",
    "n_bundles", "n_official", "n_third_party", "bundles", "official_bundles", "third_party_bundles",
    "third_party_in_dataset", "third_party_not_in_dataset", "linked_bundle_repos", "self_bundles",
    "spec_kinds", "n_dependencies",
    "user_patch", "user_patch_ops", "user_rows_inserted", "user_override_config", "user_override_disable",
    "user_override_ids", "user_disable_ids", "user_official_inserted", "user_other_inserted",
    "user_js_values", "user_js_env", "user_js_exec", "user_agent_mcp", "user_agent_preset", "user_agent_skills",
    "repo_stars", "repo_forks", "repo_created_at", "repo_pushed_at", "repo_language", "repo_topics",
]
ENTRY_COLUMNS = [
    "profile_id", "profile_repo", "order", "n_bundles", "bundle", "kind", "spec", "spec_kind",
    "in_bundle_dataset", "bundle_repos_n", "bundle_repos", "self_reference",
]


def _fetch_user_patch(row: dict) -> dict:
    url = raw_url(row["html_url"]).rsplit("/", 1)[0] + "/cordis.patch.yml"
    status, text = http_get(url)
    return {"html_url": row["html_url"], "status": "ok" if status == 200 else f"http_{status}",
            "text": text if status == 200 else ""}


def main(limit: int | None = None) -> None:
    cfg = load_config()
    checked = collection_file(cfg, "dsh_profile_repos/dsh_profile_package_json_checked.json")
    entries_path = collection_file(cfg, "dsh_profile_repos/dsh_profile_entries.json")
    metrics_path = collection_file(cfg, "dsh_profile_repos/dsh_profile_repo_metrics.json")
    out = data_path("profiles", sample=bool(limit))
    banner(STAGE, "profiles: bundle list + pins + upstream links + user patch layer  ->  one row per profile",
           [checked, entries_path, metrics_path, "raw.githubusercontent.com (cordis.patch.yml beside each profile)"], out)

    rows = [r for r in json.load(open(checked)) if r.get("population") == "profile"]
    entries = defaultdict(list)
    for e in json.load(open(entries_path)):
        entries[(e["profile_repo"], e["profile_path"])].append(e)
    metrics = {m["repo_name"]: m for m in json.load(open(metrics_path)) if m.get("api_status") == 200}
    logging.info("input: %s profiles in %s repos, %s bundle entries", f"{len(rows):,}",
                 f"{len({r['repo'] for r in rows}):,}", f"{sum(len(v) for v in entries.values()):,}")
    if limit:
        random.seed(7)
        rows = random.sample(rows, min(limit, len(rows)))
        logging.info("--limit %d: random sample (seed 7), output goes to %s", limit, out)

    cache_path = STAGE_DIR / "user_patches.jsonl"
    cache = {c["html_url"]: c for c in read_jsonl(cache_path)}
    todo = [r for r in rows if r["html_url"] not in cache or cache[r["html_url"]]["status"] in ("http_0", "http_429")]
    logging.info("user patch layers: %s cached, %s to fetch", f"{len(rows) - len(todo):,}", f"{len(todo):,}")
    prog = Progress(STAGE, len(todo))
    log = JsonlAppender(cache_path)
    with ThreadPoolExecutor(cfg["fetch_workers"]) as pool:
        for got in pool.map(_fetch_user_patch, todo):
            cache[got["html_url"]] = got
            log.write(got)
            prog.step({"ok": "user patch found", "http_404": "no user patch"}.get(got["status"], "error"),
                      got["html_url"].split("/blob/")[0][19:])
    log.close()
    if todo:
        prog.finish()

    out_rows = []
    for r in rows:
        es = sorted(entries.get((r["repo"], r["path"]), []), key=lambda e: e["order"])
        third = [e for e in es if e["kind"] == "third_party"]
        up = cache.get(r["html_url"], {})
        doc = None
        if up.get("status") == "ok":
            try:
                doc = load_patch(up["text"])
            except Exception:
                up = {**up, "status": "yaml_error"}
        p = summarize_patch([doc] if doc is not None else [])
        d = r["path"].rsplit("/", 1)[0] if "/" in r["path"] else ""
        m = r.get("manifest") or {}
        met = metrics.get(r["repo"], {})
        out_rows.append({
            "profile_id": f"{r['repo']}:{r['path']}", "repo": r["repo"], "path": r["path"], "dir": d or ".",
            "commit": blob_sha(r["html_url"]), "html_url": r["html_url"], "file_name": r["path"].rsplit("/", 1)[-1],
            "context": next((k for k, rx in CONTEXT if rx.search(r["path"])), "other"),
            "name": r.get("name", ""), "private": r.get("private", ""), "also_bundle": r.get("also_bundle", ""),
            "profile_keys": r.get("profile_keys", ""),
            "n_bundles": r.get("n_bundles", 0), "n_official": r.get("n_official", 0),
            "n_third_party": r.get("n_third_party", 0), "bundles": r.get("bundles", ""),
            "official_bundles": [e["bundle"] for e in es if e["kind"] == "official"],
            "third_party_bundles": [e["bundle"] for e in third],
            "third_party_in_dataset": sum(bool(e["in_bundle_dataset"]) for e in third),
            "third_party_not_in_dataset": sum(not e["in_bundle_dataset"] for e in third),
            "linked_bundle_repos": sorted({x for e in third for x in e["bundle_repos"].split("|") if x}),
            "self_bundles": sum(bool(e["self_reference"]) for e in third),
            "spec_kinds": [f"{k}:{v}" for k, v in Counter(e["spec_kind"] for e in third).most_common()],
            "n_dependencies": len(m.get("dependencies") or {}) if isinstance(m.get("dependencies"), dict) else 0,
            "user_patch": up.get("status", "not_fetched") == "ok",
            **{f"user_{k}": p[k] for k in ("patch_ops", "rows_inserted", "override_config", "override_disable",
                                           "override_ids", "disable_ids", "official_inserted", "other_inserted",
                                           "js_values", "js_env", "js_exec", "agent_mcp", "agent_preset", "agent_skills")},
            "repo_stars": met.get("stars", ""), "repo_forks": met.get("forks", ""),
            "repo_created_at": met.get("created_at", ""), "repo_pushed_at": met.get("pushed_at", ""),
            "repo_language": met.get("language", ""), "repo_topics": met.get("topics", ""),
        })
    write_csv(out, COLUMNS, out_rows)

    # One row per (profile, bundle entry). Official names are in-box (they resolve from the
    # dsh installation), so their repo list -- copies of DeepSeek's packages -- is not carried.
    entry_rows = []
    for r in rows:
        for e in sorted(entries.get((r["repo"], r["path"]), []), key=lambda e: e["order"]):
            repos = [x for x in e["bundle_repos"].split("|") if x] if e["kind"] == "third_party" else []
            entry_rows.append({
                "profile_id": f"{r['repo']}:{r['path']}", "profile_repo": r["repo"], "order": e["order"],
                "n_bundles": r.get("n_bundles", 0), "bundle": e["bundle"], "kind": e["kind"], "spec": e["spec"],
                "spec_kind": e["spec_kind"], "in_bundle_dataset": bool(e["in_bundle_dataset"]) if repos else
                (False if e["kind"] == "third_party" else ""), "bundle_repos_n": len(repos), "bundle_repos": repos,
                "self_reference": e["self_reference"] if e["kind"] == "third_party" else "",
            })
    write_csv(data_path("profile_entries", sample=bool(limit)), ENTRY_COLUMNS, entry_rows)
    logging.info("summary: with third-party bundles %s | user patch committed %s | contexts %s",
                 f"{sum(x['n_third_party'] > 0 for x in out_rows):,}", f"{sum(x['user_patch'] for x in out_rows):,}",
                 dict(Counter(x["context"] for x in out_rows).most_common()))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="test on a random sample of N profiles (writes data/_sample/)")
    a = ap.parse_args()
    setup_logging("2_profiles")
    main(a.limit)
