#!/usr/bin/env python3
"""Stage 1 -- data/bundles.csv: one row per third-party DSH bundle.

A bundle is a package.json declaring `dsh.bundle.patch` (validated by
1_collection/collect_dsh.py). Each row joins three things:

  manifest   the package.json the search indexed (already stored by the collection)
  patch      the bundle's patch file(s), fetched from raw.githubusercontent at the
             SAME commit as the manifest (no API quota) and parsed with a loader that
             accepts `!!js`; summarised by common/patch.py
  repo       the repository metrics from the collection

Flags, not filters: fixtures/examples/templates and byte-identical copies are
marked (`path_kind`, `duplicate_group_size`) so the analysis decides what to drop.

Schema of package.json.dsh: packages/util/package-manifest/src/types.ts --
`manifestVersion`, `bundle`, `profile`, `client` only; any other key under `dsh`
is recorded in `dsh_unknown_keys` (e.g. `engines`, `compatibility`).

Resume: fetched patch files are cached in out/1_bundles/patches.jsonl.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import posixpath
import random
import re
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from common.patch import summarize_patch
from common.util import (OFFICIAL_SCOPE, OUT, JsonlAppender, Progress, banner, blob_sha, collection_file,
                         data_path, github_repo, http_get, load_config, load_patch, range_kind, raw_url,
                         read_jsonl, setup_logging, write_csv)

STAGE = 1
STAGE_DIR = OUT / "1_bundles"
KNOWN_DSH_KEYS = {"manifestVersion", "bundle", "profile", "client"}
FIXTURE_DIR = re.compile(r"(^|/)(tests?|__tests__|fixtures?|__fixtures__|examples?|samples?|templates?|"
                         r"demos?|e2e|spec|playground|scaffolds?)(/|$)", re.I)

COLUMNS = [
    # identity
    "bundle_id", "repo", "path", "dir", "commit", "html_url", "path_kind", "bundles_in_repo",
    "name", "scope", "version", "private", "description", "license", "type", "icon", "keywords_n", "dsh_keyword",
    # roles
    "has_code", "has_client", "client_platform", "client_inject_n", "client_immediately", "client_external_n",
    "has_client_export", "manifest_version", "dsh_unknown_keys",
    # compatibility
    "engines_dsh", "engines_dsh_kind", "engines_node",
    "peer_official_n", "peer_official", "peer_official_range_kinds", "peer_cordis", "peer_cordis_kind",
    "dep_official_n", "dep_official", "dep_cordis", "devdep_official_n", "peer_other_n", "dep_other_n",
    # distribution
    "files_declared", "files_ship_patch", "script_prepare", "script_build", "script_test", "script_typecheck",
    "repository_url", "repository_repo", "repository_matches", "publish_config", "has_bin",
    # patch
    "patch_files", "patch_files_n", "patch_status", "patch_ops", "rows_inserted", "rows_nested",
    "insert_self", "insert_sibling", "insert_official", "insert_other", "insert_local_path", "groups", "isolates",
    "override_config", "override_disable", "override_other", "override_ids", "disable_ids",
    "official_inserted", "other_inserted", "js_values", "js_env", "js_exec",
    "agent_mcp", "agent_preset", "agent_skills", "agent_instructions",
    "agent_hooks_claude_code", "agent_hooks_codex", "agent_claude_code_mods",
    "config_only",
    # duplicates
    "content_hash", "duplicate_group_size",
    # repo
    "repo_stars", "repo_forks", "repo_created_at", "repo_pushed_at", "repo_language", "repo_license",
    "repo_topics", "repo_size_kb", "repo_archived", "repo_default_branch",
]


def _patch_list(manifest: dict) -> list[str]:
    p = (manifest.get("dsh") or {}).get("bundle", {}).get("patch")
    return [p] if isinstance(p, str) else [x for x in p if isinstance(x, str)] if isinstance(p, list) else []


def _fetch_patches(row: dict) -> dict:
    """Download every patch file of one bundle at the indexed commit."""
    base = raw_url(row["html_url"]).rsplit("/", 1)[0]
    files = []
    for p in _patch_list(row["manifest"]):
        rel = posixpath.normpath(p.lstrip("/"))
        if rel.startswith(".."):
            files.append({"file": p, "status": "outside_package"})
            continue
        status, text = http_get(f"{base}/{rel}")
        files.append({"file": p, "status": "ok" if status == 200 else f"http_{status}", "text": text if status == 200 else ""})
    return {"html_url": row["html_url"], "files": files}


def _files_cover(files, path: str) -> bool:
    """Would npm's `files` list ship this path? (directory entries and simple globs)"""
    rel = posixpath.normpath(path.lstrip("./")) if path.startswith("./") else posixpath.normpath(path)
    for f in files:
        if not isinstance(f, str):
            continue
        f = posixpath.normpath(f[2:] if f.startswith("./") else f).rstrip("/")
        if f in (".", "*", "**") or rel == f or rel.startswith(f + "/"):
            return True
        if any(c in f for c in "*?[") and re.fullmatch(re.escape(f).replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
                                                         .replace(r"\?", "."), rel):
            return True
    return False


def _deps(manifest: dict, key: str) -> dict:
    d = manifest.get(key)
    return {k: v for k, v in d.items() if isinstance(k, str)} if isinstance(d, dict) else {}


def build_row(r: dict, patches: dict, siblings: set[str], n_in_repo: int, metrics: dict) -> dict:
    m = r["manifest"]
    dsh = m.get("dsh") if isinstance(m.get("dsh"), dict) else {}
    client = dsh.get("client") if isinstance(dsh.get("client"), dict) else {}
    engines = m.get("engines") if isinstance(m.get("engines"), dict) else {}
    exports = m.get("exports")
    peers, deps, devdeps = _deps(m, "peerDependencies"), _deps(m, "dependencies"), _deps(m, "devDependencies")
    off = lambda d: {k: v for k, v in d.items() if k.startswith(OFFICIAL_SCOPE)}
    peer_off, dep_off = off(peers), off(deps)
    files = m.get("files") if isinstance(m.get("files"), list) else None
    plist = _patch_list(m)
    name = r.get("name") or ""
    d = r["path"].rsplit("/", 1)[0] if "/" in r["path"] else ""
    repo_url = m.get("repository")
    repo_of_url = github_repo(repo_url)
    scripts = m.get("scripts") if isinstance(m.get("scripts"), dict) else {}

    texts, statuses, docs = [], [], []
    for f in patches.get("files", []):
        statuses.append(f["status"])
        if f["status"] == "ok":
            texts.append(f["text"])
            try:
                docs.append(load_patch(f["text"]))
            except Exception:
                statuses[-1] = "yaml_error"
    p = summarize_patch(docs, name, siblings - {name})
    status = ("ok" if statuses and all(s == "ok" for s in statuses) else
              "none" if not statuses else "partial" if "ok" in statuses else statuses[0])

    keywords = [k for k in m.get("keywords", []) if isinstance(k, str)] if isinstance(m.get("keywords"), list) else []
    has_code = bool(m.get("main") or exports or m.get("module"))
    ident = {k: v for k, v in m.items() if k not in ("name", "version", "description", "repository", "homepage",
                                                      "bugs", "author", "keywords")}
    content_hash = hashlib.sha1((json.dumps(ident, sort_keys=True, default=str) + "\0" + "\0".join(texts))
                                .encode()).hexdigest()[:16]
    met = metrics.get(r["repo"], {})
    return {
        "bundle_id": f"{r['repo']}:{d or '.'}", "repo": r["repo"], "path": r["path"], "dir": d or ".",
        "commit": blob_sha(r["html_url"]), "html_url": r["html_url"],
        "path_kind": "fixture_or_example" if FIXTURE_DIR.search(d) else ("root" if not d else "nested"),
        "bundles_in_repo": n_in_repo,
        "name": name, "scope": name.split("/")[0] if name.startswith("@") else "",
        "version": r.get("version", ""), "private": bool(m.get("private")),
        "description": (m.get("description") or "")[:300] if isinstance(m.get("description"), str) else "",
        "license": m.get("license") if isinstance(m.get("license"), str) else "",
        "type": m.get("type", "") if isinstance(m.get("type"), str) else "",
        "icon": bool(m.get("icon")), "keywords_n": len(keywords),
        "dsh_keyword": any(k.lower() in ("dsh", "dsh-plugin", "deepseek-harness", "dsh-bundle") for k in keywords),
        "has_code": has_code, "has_client": bool(client),
        "client_platform": client.get("platform", "") if isinstance(client.get("platform"), str) else "",
        "client_inject_n": len(client.get("inject") or []) if isinstance(client.get("inject"), list) else 0,
        "client_immediately": bool(client.get("immediately")),
        "client_external_n": len(client.get("external") or []) if isinstance(client.get("external"), list) else 0,
        "has_client_export": isinstance(exports, dict) and "./client" in exports,
        "manifest_version": dsh.get("manifestVersion", ""),
        "dsh_unknown_keys": sorted(set(dsh) - KNOWN_DSH_KEYS),
        "engines_dsh": engines.get("dsh", "") if isinstance(engines.get("dsh"), str) else "",
        "engines_dsh_kind": range_kind(engines["dsh"]) if isinstance(engines.get("dsh"), str) else "",
        "engines_node": engines.get("node", "") if isinstance(engines.get("node"), str) else "",
        "peer_official_n": len(peer_off), "peer_official": sorted(peer_off),
        "peer_official_range_kinds": sorted({range_kind(v) for v in peer_off.values()}),
        "peer_cordis": peers.get("@deepseek-ai/cordis", ""),
        "peer_cordis_kind": range_kind(peers["@deepseek-ai/cordis"]) if "@deepseek-ai/cordis" in peers else "",
        "dep_official_n": len(dep_off), "dep_official": sorted(dep_off),
        "dep_cordis": "@deepseek-ai/cordis" in deps,
        "devdep_official_n": len(off(devdeps)),
        "peer_other_n": len(peers) - len(peer_off), "dep_other_n": len(deps) - len(dep_off),
        "files_declared": files is not None,
        "files_ship_patch": "" if files is None else all(_files_cover(files, x) for x in plist),
        "script_prepare": "prepare" in scripts, "script_build": "build" in scripts,
        "script_test": "test" in scripts, "script_typecheck": "typecheck" in scripts,
        "repository_url": (repo_url.get("url", "") if isinstance(repo_url, dict) else repo_url or "")[:200]
        if isinstance(repo_url, (str, dict)) else "",
        "repository_repo": repo_of_url,
        "repository_matches": "" if not repo_of_url else repo_of_url == r["repo"].lower(),
        "publish_config": isinstance(m.get("publishConfig"), dict), "has_bin": bool(m.get("bin")),
        "patch_files": plist, "patch_files_n": len(plist), "patch_status": status,
        **p,
        "config_only": not has_code and p["insert_self"] == 0,
        "content_hash": content_hash,
        "repo_stars": met.get("stars", ""), "repo_forks": met.get("forks", ""),
        "repo_created_at": met.get("created_at", ""), "repo_pushed_at": met.get("pushed_at", ""),
        "repo_language": met.get("language", ""), "repo_license": met.get("license", ""),
        "repo_topics": met.get("topics", ""), "repo_size_kb": met.get("size_kb", ""),
        "repo_archived": met.get("archived", ""), "repo_default_branch": met.get("default_branch", ""),
    }


def main(limit: int | None = None) -> None:
    cfg = load_config()
    checked = collection_file(cfg, "dsh_repos/dsh_package_json_checked.json")
    metrics_path = collection_file(cfg, "dsh_repos/dsh_repo_metrics.json")
    out = data_path("bundles", sample=bool(limit))
    banner(STAGE, "bundles: manifest + patch file + repo  ->  one row per third-party bundle",
           [checked, metrics_path, "raw.githubusercontent.com (patch files, no API quota)"], out)

    rows = [r for r in json.load(open(checked)) if r.get("population") == "third_party"]
    # Code search can index one file at two commits (index drift): same repo and path, two URLs.
    # Keep the first; it is the same bundle.
    seen, unique = set(), []
    for r in rows:
        if (r["repo"], r["path"]) not in seen:
            seen.add((r["repo"], r["path"]))
            unique.append(r)
    if len(unique) < len(rows):
        logging.info("dropped %d file(s) indexed twice at different commits (same repo and path)", len(rows) - len(unique))
    rows = unique
    metrics = {m["repo_name"]: m for m in json.load(open(metrics_path)) if m.get("api_status") == 200}
    logging.info("input: %s third-party bundles in %s repos", f"{len(rows):,}", f"{len({r['repo'] for r in rows}):,}")
    if limit:
        random.seed(7)
        rows = random.sample(rows, min(limit, len(rows)))
        logging.info("--limit %d: random sample (seed 7), output goes to %s", limit, out)

    by_repo = defaultdict(list)
    for r in rows:
        by_repo[r["repo"]].append(r)
    names_in_repo = {repo: {x["name"] for x in rs if x.get("name")} for repo, rs in by_repo.items()}

    cache_path = STAGE_DIR / "patches.jsonl"
    cache = {c["html_url"]: c for c in read_jsonl(cache_path)}
    todo = [r for r in rows if r["html_url"] not in cache or
            any(f["status"].startswith("http_0") or f["status"] in ("http_429",) for f in cache[r["html_url"]]["files"])]
    logging.info("patch files: %s bundles cached, %s to fetch (%d workers)",
                 f"{len(rows) - len(todo):,}", f"{len(todo):,}", cfg["fetch_workers"])
    prog = Progress(STAGE, len(todo))
    log = JsonlAppender(cache_path)
    with ThreadPoolExecutor(cfg["fetch_workers"]) as pool:
        for got in pool.map(_fetch_patches, todo):
            cache[got["html_url"]] = got
            log.write(got)
            st = [f["status"] for f in got["files"]]
            prog.step("ok" if st and all(s == "ok" for s in st) else "no patch listed" if not st else
                      "missing file" if any(s == "http_404" for s in st) else "error", got["html_url"].split("/blob/")[0][19:])
    log.close()
    if todo:
        prog.finish()

    logging.info("building rows ...")
    out_rows = []
    for r in rows:
        out_rows.append(build_row(r, cache.get(r["html_url"], {}), names_in_repo[r["repo"]],
                                  len(by_repo[r["repo"]]), metrics))
    groups = Counter(x["content_hash"] for x in out_rows)
    for x in out_rows:
        x["duplicate_group_size"] = groups[x["content_hash"]]
    write_csv(out, COLUMNS, out_rows)

    c = lambda k: sum(1 for x in out_rows if x[k] is True or (isinstance(x[k], int) and not isinstance(x[k], bool) and x[k] > 0))
    logging.info("summary: patch ok %s | config-only %s | with client %s | overrides %s | disables %s | !!js %s "
                 "(exec %s) | fixtures/examples %s | in duplicate groups %s",
                 *(f"{v:,}" for v in (sum(x["patch_status"] == "ok" for x in out_rows), c("config_only"), c("has_client"),
                                      c("override_config"), c("override_disable"), c("js_values"), c("js_exec"),
                                      sum(x["path_kind"] == "fixture_or_example" for x in out_rows),
                                      sum(x["duplicate_group_size"] > 1 for x in out_rows))))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="test on a random sample of N bundles (writes data/_sample/)")
    a = ap.parse_args()
    setup_logging("1_bundles")
    main(a.limit)
