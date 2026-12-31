#!/usr/bin/env python3
"""Stage 4 -- full clones on sail + data/clones.csv: one row per cloned repository.

Which repos. Every repository holding at least one third-party bundle whose star
count is ABOVE `star_threshold` (default 10, as in the extend-plugins study).

Clones are FULL -- no `--filter=blob:none`, no `--depth`. The history questions
(how a bundle's peers, engines.dsh and patch rows changed across DSH releases)
read old file contents; a blobless clone fetches each old blob lazily, and in
extend-plugins a blobless measurement found 33.8% of the needed blobs missing.

Each clone is written to `clone_stage_dir` first and moved into `clone_root`
only once complete, so an interrupted run never leaves a half clone that looks
finished. Resume is the default: a repo already recorded ok is skipped.

Per clone the CSV records the git facts the later analysis needs, and checks the
clone against the collection: are the commits the search indexed present, and
how many bundles does HEAD declare versus how many the search found.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import shutil
import subprocess
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common.util import (OFFICIAL_REPO, OUT, JsonlAppender, Progress, banner, blob_sha, collection_file, data_path,
                         fmt_secs, load_config, read_jsonl, setup_logging, write_csv)

STAGE = 4
STAGE_DIR = OUT / "4_clones"
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1", "GIT_ASKPASS": "true"}

COLUMNS = [
    "repo", "stars", "size_kb_api", "clone_status", "error", "clone_path", "cloned_at", "clone_seconds",
    "disk_mb", "default_branch", "head_sha", "n_commits", "first_commit_at", "last_commit_at", "n_authors", "n_tags",
    "indexed_commits", "indexed_commits_present", "bundles_collected", "bundle_dirs_collected",
    "bundles_at_head", "bundle_dirs_at_head", "bundles_at_head_not_collected", "commits_touching_bundles",
]


def git(args: list[str], cwd: Path | None = None, timeout: int = 600) -> str:
    return subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, capture_output=True, text=True,
                          timeout=timeout, check=True).stdout


def safe_name(repo: str) -> str:
    return repo.replace("/", "__")


def _bundles_at_head(dest: Path) -> list[str]:
    """Directories of package.json files at HEAD that declare dsh.bundle.patch."""
    try:
        files = git(["grep", "-l", "--fixed-strings", '"bundle"', "HEAD", "--", "*package.json"], dest, 300)
    except subprocess.CalledProcessError:
        return []  # grep exits 1 when nothing matches
    dirs = []
    for line in files.splitlines():
        path = line.split(":", 1)[1] if line.startswith("HEAD:") else line
        if "node_modules/" in path or not path.endswith("package.json"):
            continue
        try:
            m = json.loads(git(["show", f"HEAD:{path}"], dest, 60))
            if isinstance(m, dict) and isinstance((m.get("dsh") or {}).get("bundle"), dict) and m["dsh"]["bundle"].get("patch"):
                dirs.append(path.rsplit("/", 1)[0] if "/" in path else ".")
        except Exception:
            continue
    return sorted(dirs)


def _facts(dest: Path, job: dict) -> dict:
    f = {}
    f["head_sha"] = git(["rev-parse", "HEAD"], dest).strip()
    try:
        f["default_branch"] = git(["symbolic-ref", "--short", "HEAD"], dest).strip()
    except subprocess.CalledProcessError:
        f["default_branch"] = ""
    f["n_commits"] = int(git(["rev-list", "--count", "HEAD"], dest).strip())
    dates = git(["log", "--format=%cI", "HEAD"], dest, 900).split()
    f["first_commit_at"], f["last_commit_at"] = (dates[-1], dates[0]) if dates else ("", "")
    f["n_authors"] = len(set(git(["log", "--format=%ae", "HEAD"], dest, 900).split()))
    f["n_tags"] = len(git(["tag"], dest).split())
    present = 0
    for sha in job["indexed_commits"]:
        try:
            git(["cat-file", "-e", f"{sha}^{{commit}}"], dest, 60)
            present += 1
        except subprocess.CalledProcessError:
            pass
    f["indexed_commits_present"] = present
    head_dirs = _bundles_at_head(dest)
    f["bundles_at_head"], f["bundle_dirs_at_head"] = len(head_dirs), head_dirs
    f["bundles_at_head_not_collected"] = len(set(head_dirs) - set(job["bundle_dirs"]))
    paths = [] if "." in job["bundle_dirs"] else [d for d in job["bundle_dirs"]]
    f["commits_touching_bundles"] = int(git(["rev-list", "--count", "HEAD", "--", *paths], dest, 900).strip()) \
        if paths else f["n_commits"]
    f["disk_mb"] = round(sum(p.stat().st_size for p in dest.rglob("*") if p.is_file()) / 2**20, 1)
    return f


def clone_one(job: dict, cfg: dict) -> dict:
    repo = job["repo"]
    dest = Path(cfg["clone_root"]) / safe_name(repo)
    stage = Path(cfg["clone_stage_dir"]) / safe_name(repo)
    base = {"repo": repo, "stars": job["stars"], "size_kb_api": job["size_kb"], "clone_path": str(dest),
            "indexed_commits": len(job["indexed_commits"]), "bundles_collected": len(job["bundle_dirs"]),
            "bundle_dirs_collected": job["bundle_dirs"]}
    logging.info("[clone] start %-50s %6s stars  ~%s MB", repo, f"{job['stars']:,}", f"{job['size_kb'] / 1024:,.0f}")
    t0 = time.monotonic()
    try:
        if not (dest / ".git").exists():
            if stage.exists():
                shutil.rmtree(stage)
            stage.parent.mkdir(parents=True, exist_ok=True)
            git(["clone", "--quiet", f"https://github.com/{repo}.git", str(stage)], timeout=cfg["git_timeout"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stage), str(dest))
        facts = _facts(dest, job)
        row = {**base, **facts, "clone_status": "ok", "error": "",
               "cloned_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "clone_seconds": round(time.monotonic() - t0, 1)}
        logging.info("[clone] done  %-50s ok in %s | %s MB | %s commits | bundles head %d / collected %d",
                     repo, fmt_secs(row["clone_seconds"]), f"{row['disk_mb']:,}", f"{row['n_commits']:,}",
                     row["bundles_at_head"], row["bundles_collected"])
        return row
    except subprocess.TimeoutExpired:
        status, err = "timeout", f"git exceeded {cfg['git_timeout']}s"
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or "").strip().splitlines()
        err = msg[-1][:300] if msg else f"exit {e.returncode}"
        status = "gone" if any(s in err.lower() for s in ("not found", "could not read username", "authentication failed", "access denied",
                                                          "repository unavailable", "dmca")) else "failed"
    except Exception as e:  # disk full, permission, ...
        status, err = "failed", f"{type(e).__name__}: {e}"[:300]
    shutil.rmtree(stage, ignore_errors=True)
    logging.warning("[clone] done  %-50s %s: %s", repo, status.upper(), err)
    return {**base, "clone_status": status, "error": err, "cloned_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "clone_seconds": round(time.monotonic() - t0, 1)}


def select(cfg: dict) -> list[dict]:
    rows = json.load(open(collection_file(cfg, "dsh_repos/dsh_package_json_checked.json")))
    metrics = {m["repo_name"]: m for m in json.load(open(collection_file(cfg, "dsh_repos/dsh_repo_metrics.json")))
               if m.get("api_status") == 200}
    jobs = defaultdict(lambda: {"bundle_dirs": set(), "indexed_commits": set()})
    for r in rows:
        if r.get("population") != "third_party" or r["repo"].lower() == OFFICIAL_REPO:
            continue
        m = metrics.get(r["repo"])
        if not m or int(m.get("stars") or 0) <= cfg["star_threshold"]:
            continue
        j = jobs[r["repo"]]
        j.update(repo=r["repo"], stars=int(m["stars"]), size_kb=int(m.get("size_kb") or 0))
        j["bundle_dirs"].add(r["path"].rsplit("/", 1)[0] if "/" in r["path"] else ".")
        j["indexed_commits"].add(blob_sha(r["html_url"]))
    out = [{**j, "bundle_dirs": sorted(j["bundle_dirs"]), "indexed_commits": sorted(j["indexed_commits"])}
           for j in jobs.values()]
    return sorted(out, key=lambda j: j["size_kb"])  # small first: early rows land fast, giants last


def main(limit: int | None = None, retry_failed: bool = False) -> None:
    cfg = load_config()
    out = data_path("clones", sample=bool(limit))
    banner(STAGE, f"clones: FULL git clones of repos with > {cfg['star_threshold']} stars  ->  one row per repo",
           ["1_collection dsh_repos (bundles + repo metrics)", "https://github.com/<repo>.git"],
           Path(cfg["clone_root"]))
    jobs = select(cfg)
    total_gb = sum(j["size_kb"] for j in jobs) / 2**20
    logging.info("selected %s repos (%.1f GB by the API's size; a checkout roughly doubles it)", f"{len(jobs):,}", total_gb)
    if limit:
        random.seed(7)
        small = [j for j in jobs if j["size_kb"] < 20_000]
        jobs = sorted(random.sample(small, min(limit, len(small))), key=lambda j: j["size_kb"])
        logging.info("--limit %d: random sample of repos under 20 MB (seed 7)", limit)

    root = Path(cfg["clone_root"])
    root.mkdir(parents=True, exist_ok=True)
    free_gb = shutil.disk_usage(root).free / 2**30
    logging.info("clone root %s | stage %s | free %.0f GB | %d workers | git timeout %ss",
                 root, cfg["clone_stage_dir"], free_gb, cfg["clone_workers"], cfg["git_timeout"])
    if free_gb < 3 * total_gb and not limit:
        logging.warning("free space is less than 3x the selected size -- watch the disk")

    done_path = STAGE_DIR / "_done.jsonl"
    done = {d["repo"]: d for d in read_jsonl(done_path)}
    if retry_failed:
        done = {k: v for k, v in done.items() if v["clone_status"] == "ok"}
    todo = [j for j in jobs if j["repo"] not in done]
    logging.info("resume: %s already done, %s to clone", f"{len(jobs) - len(todo):,}", f"{len(todo):,}")

    prog = Progress(STAGE, len(todo), every=0)  # one line per finished repo
    log = JsonlAppender(done_path)
    with ThreadPoolExecutor(cfg["clone_workers"]) as pool:
        for row in pool.map(lambda j: clone_one(j, cfg), todo):
            done[row["repo"]] = row
            log.write(row)
            prog.step(row["clone_status"], row["repo"])
    log.close()
    if todo:
        prog.finish()

    rows = [done[j["repo"]] for j in jobs if j["repo"] in done]
    write_csv(out, COLUMNS, rows)
    ok = [r for r in rows if r["clone_status"] == "ok"]
    logging.info("summary: ok %s / %s | disk %.1f GB | indexed commits present %s/%s | bundles at HEAD %s vs collected %s",
                 f"{len(ok):,}", f"{len(rows):,}", sum(r.get("disk_mb", 0) for r in ok) / 1024,
                 f"{sum(r.get('indexed_commits_present', 0) for r in ok):,}", f"{sum(r['indexed_commits'] for r in ok):,}",
                 f"{sum(r.get('bundles_at_head', 0) for r in ok):,}", f"{sum(r['bundles_collected'] for r in ok):,}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--limit", type=int, help="test on N small repos (writes data/_sample/; clones still go to clone_root)")
    ap.add_argument("--retry-failed", action="store_true", help="try failed/timeout/gone repos again")
    a = ap.parse_args()
    setup_logging("4_clones")
    main(a.limit, a.retry_failed)
