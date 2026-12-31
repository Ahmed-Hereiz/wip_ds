#!/usr/bin/env python3
"""Builder 1 -- the official side at every DSH release tag (33 tags, 0.1.0-rc.7 .. 0.2.1-rc.3).

  out/tags.csv                 tag, commit date
  out/official/<tag>/<bundle>/ package.json + every patch file it lists, for each packages/bundle/*
  out/official_packages.csv    official package name -> source category (packages/<category>/<dir>),
                               from each package.json in the repo; the union over all tags

Uses `gh api` for tag dates and trees, raw.githubusercontent.com for file contents. Resumes.
"""

import csv
import json
import subprocess
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = "deepseek-ai/deepseek-harness"
OUT = Path(__file__).resolve().parent / "out"
(OUT / "official").mkdir(parents=True, exist_ok=True)


def gh(path: str, jq: str) -> str:
    return subprocess.run(["gh", "api", path, "--paginate", "--jq", jq], capture_output=True, text=True, check=True).stdout


def raw(tag: str, path: str) -> str:
    with urllib.request.urlopen(f"https://raw.githubusercontent.com/{REPO}/{tag}/{path}", timeout=60) as r:
        return r.read().decode()


tags = [t for t in gh(f"repos/{REPO}/tags?per_page=100", ".[].name").split() if t.startswith("dsh-v")]
if not (OUT / "tags.csv").exists():
    with ThreadPoolExecutor(8) as pool:
        dates = list(pool.map(lambda t: gh(f"repos/{REPO}/commits/{t}", ".commit.committer.date").split()[0], tags))
    with open(OUT / "tags.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tag", "date"])
        w.writerows(sorted(zip(tags, dates), key=lambda x: x[1]))
print(len(tags), "tags")

pkg_paths = set()
for tag in tags:
    tree = gh(f"repos/{REPO}/git/trees/{tag}?recursive=1", ".tree[].path").split("\n")
    pkg_paths |= {p for p in tree if p.startswith("packages/") and p.count("/") == 3 and p.endswith("/package.json")}
    for p in tree:
        if p.startswith("packages/bundle/") and p.count("/") == 3 and p.endswith("/package.json"):
            b = p.split("/")[2]
            d = OUT / "official" / tag / b
            if (d / "package.json").exists():
                continue
            d.mkdir(parents=True, exist_ok=True)
            man = json.loads(raw(tag, p))
            patch = ((man.get("dsh") or {}).get("bundle") or {}).get("patch") or []
            for f in [patch] if isinstance(patch, str) else patch:
                (d / f.lstrip("./")).parent.mkdir(parents=True, exist_ok=True)
                (d / f.lstrip("./")).write_text(raw(tag, f"packages/bundle/{b}/{f.lstrip('./')}"))
            (d / "package.json").write_text(json.dumps(man, indent=1))
    print(tag, "ok")

# name -> category, from the newest tag that has the path
pkg_file = OUT / "official_packages.csv"
if not pkg_file.exists():
    def name_of(path):
        for tag in reversed(sorted(tags)):
            try:
                return json.loads(raw(tag, path)).get("name", ""), path.split("/")[1]
            except Exception:
                continue
        return "", path.split("/")[1]
    with ThreadPoolExecutor(16) as pool:
        got = list(pool.map(name_of, sorted(pkg_paths)))
    with open(pkg_file, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "category"])
        w.writerows(sorted({g for g in got if g[0]}))
print("packages:", sum(1 for _ in open(pkg_file)) - 1)
