#!/usr/bin/env python3
"""Stage 3 -- data/npm.csv: one row per third-party bundle package name, from the npm registry.

Which names. Every non-private third-party bundle name from the bundle dataset,
plus every third-party bundle a public profile installs. A `private: true`
package "prevents npm publication" (types.ts), so private-only names are listed
with npm_status=private and not queried.

What is kept. The registry document (packument) gives the full publication
history; the CSV carries per-package facts, and the per-version timeline --
version, time, gitHead, engines.dsh, @deepseek-ai/* peer ranges, dsh.bundle
present -- goes to out/3_npm/timelines.jsonl for the co-evolution analysis.
Monthly downloads come from api.npmjs.org.

The npm -> GitHub join. `repository_repo` is the GitHub repo the latest version
names; `repository_in_dataset` says whether that is one of the repos where the
bundle was found. `latest_githead_in_dataset_commit` is left to the clone stage,
which can test the commit against the history.

Resume: out/3_npm/registry.jsonl (one line per name).
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from common.util import (OFFICIAL_SCOPE, OUT, JsonlAppender, Progress, banner, collection_file, data_path,
                         github_repo, http_get, load_config, read_jsonl, setup_logging, write_csv)

STAGE = 3
STAGE_DIR = OUT / "3_npm"
NPM_NAME = re.compile(r"^(@[a-z0-9][a-z0-9._~-]*/)?[a-z0-9][a-z0-9._~-]*$")
DOWNLOAD_WORKERS = 4  # api.npmjs.org rate-limits harder than the registry

COLUMNS = [
    "name", "bundles_n", "dataset_repos", "all_private", "in_profiles_n",
    "npm_status", "n_versions", "first_published", "last_published", "latest_version", "latest_published",
    "dist_tags", "deprecated_latest", "unpublished", "license", "maintainers_n",
    "repository_url", "repository_repo", "repository_in_dataset",
    "latest_githead", "latest_engines_dsh", "latest_peer_official", "latest_has_dsh_bundle",
    "versions_with_engines_dsh", "versions_with_dsh_bundle", "downloads_last_month",
]


def _summarize(name: str, status: int, text: str) -> tuple[dict, dict | None]:
    if status == 404:
        return {"name": name, "npm_status": "not_on_npm"}, None
    if status != 200:
        return {"name": name, "npm_status": f"http_{status}"}, None
    try:
        doc = json.loads(text)
    except json.JSONDecodeError:
        return {"name": name, "npm_status": "bad_json"}, None
    times = doc.get("time") or {}
    versions = doc.get("versions") or {}
    if not versions and "unpublished" in times:
        return {"name": name, "npm_status": "unpublished", "unpublished": True,
                "last_published": str(times.get("unpublished", {}).get("time", ""))[:19]}, None
    tags = doc.get("dist-tags") or {}
    latest = tags.get("latest") or (sorted(versions, key=lambda v: times.get(v, ""))[-1] if versions else "")
    lv = versions.get(latest) or {}
    timeline = []
    for v, meta in versions.items():
        eng = meta.get("engines") if isinstance(meta.get("engines"), dict) else {}
        peers = meta.get("peerDependencies") if isinstance(meta.get("peerDependencies"), dict) else {}
        dsh = meta.get("dsh") if isinstance(meta.get("dsh"), dict) else {}
        timeline.append({
            "version": v, "time": times.get(v, ""), "gitHead": meta.get("gitHead", ""),
            "engines_dsh": eng.get("dsh", "") if isinstance(eng.get("dsh"), str) else "",
            "peer_official": {k: x for k, x in peers.items() if k.startswith(OFFICIAL_SCOPE)},
            "dsh_bundle": isinstance(dsh.get("bundle"), dict), "dsh_client": isinstance(dsh.get("client"), dict),
            "deprecated": bool(meta.get("deprecated")),
        })
    timeline.sort(key=lambda t: t["time"])
    published = [t["time"] for t in timeline if t["time"]]
    lic = lv.get("license") or doc.get("license") or ""
    repo_url = lv.get("repository") or doc.get("repository") or ""
    peer_l = (lv.get("peerDependencies") or {}) if isinstance(lv.get("peerDependencies"), dict) else {}
    eng_l = lv.get("engines") if isinstance(lv.get("engines"), dict) else {}
    row = {
        "name": name, "npm_status": "on_npm", "n_versions": len(versions),
        "first_published": published[0][:19] if published else "",
        "last_published": published[-1][:19] if published else "",
        "latest_version": latest, "latest_published": str(times.get(latest, ""))[:19],
        "dist_tags": [f"{k}:{v}" for k, v in sorted(tags.items())],
        "deprecated_latest": bool(lv.get("deprecated")), "unpublished": "unpublished" in times,
        "license": lic if isinstance(lic, str) else (lic.get("type", "") if isinstance(lic, dict) else ""),
        "maintainers_n": len(doc.get("maintainers") or []),
        "repository_url": (repo_url.get("url", "") if isinstance(repo_url, dict) else str(repo_url))[:200],
        "repository_repo": github_repo(repo_url),
        "latest_githead": lv.get("gitHead", ""),
        "latest_engines_dsh": eng_l.get("dsh", "") if isinstance(eng_l.get("dsh"), str) else "",
        "latest_peer_official": [f"{k}@{v}" for k, v in sorted(peer_l.items()) if k.startswith(OFFICIAL_SCOPE)],
        "latest_has_dsh_bundle": isinstance((lv.get("dsh") or {}).get("bundle"), dict) if isinstance(lv.get("dsh"), dict) else False,
        "versions_with_engines_dsh": sum(bool(t["engines_dsh"]) for t in timeline),
        "versions_with_dsh_bundle": sum(t["dsh_bundle"] for t in timeline),
    }
    return row, {"name": name, "versions": timeline}


def _lookup(name: str) -> dict:
    status, text = http_get("https://registry.npmjs.org/" + quote(name, safe="@"), timeout=60)
    row, timeline = _summarize(name, status, text)
    if row["npm_status"] == "on_npm":
        s, t = http_get("https://api.npmjs.org/downloads/point/last-month/" + name, timeout=30)
        try:
            row["downloads_last_month"] = json.loads(t).get("downloads", "") if s == 200 else ""
        except json.JSONDecodeError:
            row["downloads_last_month"] = ""
    return {"row": row, "timeline": timeline}


def _names(cfg: dict) -> dict[str, dict]:
    bundles = json.load(open(collection_file(cfg, "dsh_repos/dsh_package_json_checked.json")))
    info: dict[str, dict] = defaultdict(lambda: {"bundles_n": 0, "repos": set(), "private": [], "in_profiles_n": 0})
    for r in bundles:
        if r.get("population") == "third_party" and r.get("name"):
            i = info[r["name"]]
            i["bundles_n"] += 1
            i["repos"].add(r["repo"])
            i["private"].append(bool(r["manifest"].get("private")))
    try:
        for e in json.load(open(collection_file(cfg, "dsh_profile_repos/dsh_profile_entries.json"))):
            if e["kind"] == "third_party":
                info[e["bundle"]]["in_profiles_n"] += 1
    except FileNotFoundError:
        logging.warning("profile entries not found -- npm names come from bundles only")
    return info


def main(limit: int | None = None) -> None:
    cfg = load_config()
    out = data_path("npm", sample=bool(limit))
    banner(STAGE, "npm: registry document + monthly downloads  ->  one row per bundle package name",
           ["bundle names (1_collection dsh_repos) + profile entries (dsh_profile_repos)",
            "registry.npmjs.org, api.npmjs.org/downloads"], out)
    info = _names(cfg)
    names = sorted(info)
    if limit:
        random.seed(7)
        names = sorted(random.sample(names, min(limit, len(names))))
        logging.info("--limit %d: random sample (seed 7), output goes to %s", limit, out)

    private_only = {n for n in names if info[n]["private"] and all(info[n]["private"]) and not info[n]["in_profiles_n"]}
    invalid = {n for n in names if not NPM_NAME.match(n)} - private_only
    query = [n for n in names if n not in private_only and n not in invalid]
    logging.info("names: %s total | %s private-only (not queried) | %s not valid npm names | %s to look up",
                 *(f"{x:,}" for x in (len(names), len(private_only), len(invalid), len(query))))

    cache_path, tl_path = STAGE_DIR / "registry.jsonl", STAGE_DIR / "timelines.jsonl"
    cache = {c["name"]: c for c in read_jsonl(cache_path)}
    todo = [n for n in query if n not in cache or cache[n]["npm_status"].startswith("http_")]
    logging.info("registry: %s cached, %s to fetch (%d workers; downloads use %d)",
                 f"{len(query) - len(todo):,}", f"{len(todo):,}", DOWNLOAD_WORKERS * 2, DOWNLOAD_WORKERS)
    prog = Progress(STAGE, len(todo))
    log, tlog = JsonlAppender(cache_path), JsonlAppender(tl_path)
    with ThreadPoolExecutor(DOWNLOAD_WORKERS * 2) as pool:
        for got in pool.map(_lookup, todo):
            cache[got["row"]["name"]] = got["row"]
            log.write(got["row"])
            if got["timeline"]:
                tlog.write(got["timeline"])
            prog.step(got["row"]["npm_status"].replace("_", " "), got["row"]["name"])
    log.close()
    tlog.close()
    if todo:
        prog.finish()

    rows = []
    for n in names:
        i = info[n]
        base = {"name": n, "bundles_n": i["bundles_n"], "dataset_repos": sorted(i["repos"]),
                "all_private": bool(i["private"]) and all(i["private"]), "in_profiles_n": i["in_profiles_n"]}
        if n in private_only:
            rows.append({**base, "npm_status": "private"})
            continue
        if n in invalid:
            rows.append({**base, "npm_status": "invalid_name"})
            continue
        r = {**base, **cache.get(n, {"npm_status": "not_fetched"})}
        if r.get("repository_repo"):
            r["repository_in_dataset"] = r["repository_repo"] in {x.lower() for x in i["repos"]}
        rows.append(r)
    write_csv(out, COLUMNS, rows)
    st = defaultdict(int)
    for r in rows:
        st[r["npm_status"]] += 1
    logging.info("summary: %s", dict(sorted(st.items(), key=lambda kv: -kv[1])))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="test on a random sample of N names (writes data/_sample/)")
    a = ap.parse_args()
    setup_logging("3_npm")
    main(a.limit)
