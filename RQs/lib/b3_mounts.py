#!/usr/bin/env python3
"""Builder 3 -- every patch operation of every bundle, judged against the official web-profile tree
of the DSH release that was current at the bundle's commit (rq3.classify / rq3.level).

  out/operations.csv   one row per operation: bundle_id, kind, target id, official category, tag
  out/mounts.csv       one row per bundle: release tag, counts per kind, level L0-L4, categories changed,
                       product signals (bin, also a profile, client)
"""

import collections
import csv

import rq3

pop = rq3.population()
snap = rq3.snapshot()
off = rq3.Official()
names_by_repo = collections.defaultdict(set)
for r in pop:
    names_by_repo[r["repo"]].add(r["name"])

KINDS = sorted({"insert_own", "insert_sibling", "insert_official_default_pkg", "insert_official_optin",
                "insert_new_preset", "insert_other_bundle", "tune_own", "duplicate_id", *rq3.EFFECTIVE, *rq3.NOOP})
ops, mounts = [], []
for r in pop:
    s = snap[r["bundle_id"]]
    c = rq3.classify(r, s, off, names_by_repo[r["repo"]] - {r["name"]})
    lvl, cats = rq3.level(c)
    for k, i, cat in c["events"]:
        ops.append({"bundle_id": r["bundle_id"], "repo": r["repo"], "kind": k, "target": i, "category": cat, "tag": c["tag"]})
    man = s["manifest"] if isinstance(s["manifest"], dict) else {}
    dsh = man.get("dsh") if isinstance(man.get("dsh"), dict) else {}
    m = {"bundle_id": r["bundle_id"], "repo": r["repo"], "dir": r["dir"], "name": r["name"], "stars": r["repo_stars"],
         "commit": r["commit"], "commit_date": s["commit_date"][:10], "tag": c["tag"],
         "has_patch": any(s["patches"].values()), "level": lvl, "categories_changed": "|".join(cats),
         "n_categories": len(cats), "effective": sum(c["counts"][k] for k in rq3.EFFECTIVE),
         "noops": sum(c["counts"][k] for k in rq3.NOOP),
         "has_bin": bool(man.get("bin")), "is_profile": isinstance(dsh.get("profile"), dict),
         "has_client": isinstance(dsh.get("client"), dict),
         "changed_ids": "|".join(sorted({i for k, i, _ in c["events"] if k in rq3.EFFECTIVE}))}
    m.update({k: c["counts"][k] for k in KINDS})
    mounts.append(m)

with open(rq3.OUTDIR / "operations.csv", "w", newline="") as f:
    w = csv.DictWriter(f, list(ops[0]))
    w.writeheader()
    w.writerows(ops)
with open(rq3.OUTDIR / "mounts.csv", "w", newline="") as f:
    w = csv.DictWriter(f, list(mounts[0]))
    w.writeheader()
    w.writerows(mounts)
print(len(ops), "operations |", len(mounts), "bundles |", collections.Counter(m["level"] for m in mounts))
