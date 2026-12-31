"""Combination conflicts between two bundles in one DSH profile: the analysis used by f5_conflict_prone_bundles.py.

DSH applies a profile's bundle patches in order onto one tree: an override replaces a row's whole config,
an override of an unknown row id is warned about and skipped, and waterfall listeners must call next().
For a pair of bundles A, B:
  1 lost override     both override the config of the same row; the later one erases the other (order)
  2 disable vs need   A disables a row B relies on: one B configures, one B inserts, or the official skill
                      reader (skill-filesystem) when B configures skill folders for it and A brings no
                      replacement reader
  3 dangling override B overrides/disables a row that only A inserts; if B is applied first the override is
                      skipped (order)
  4 no common DSH     each bundle's DSH claim (engines.dsh, else @deepseek-ai/dsh* peers, DSH's own rule:
                      includePrerelease) accepts some DSH release, but no release accepts both
  5 shared React      both ship client code, built for different React majors (the page has one React)
  6 swallowed event   both listen to the same waterfall event and A's listener takes next but never uses it
                      (never calls it, never hands it on): placed first, it always hides B's listener (order)
                      [code scan, cloned repos; conditional short-cuts are not judged, so this is a lower bound]
  7 agent overlap     same MCP server name, same agent-preset id, or same skill name in both
  (0 same row id inserted by both: the loud case, an error at boot -- reported for reference)
Populations
  real       consecutive and non-consecutive pairs of bundles listed together in public profiles
             (tests/examples excluded), in the profile's own order
  potential  every pair of distinct bundle names in repositories with > 10 stars (one record per name,
             the most starred), i.e. what users could combine -- except pairs of two distributions
             (bundles inserting >= 20 official rows: they re-assemble the whole harness and are alternatives,
             not add-ons; a plugin on top of a distribution is kept)
Reads data/patches.jsonl, data/bundles.csv, data/profiles.csv, data/npm_registry.jsonl (DSH runtime
versions = @deepseek-ai/dsh-app-boot), the stored manifests, and out/events.csv, out/skills.csv
(scan_events.py, sail). Writes out/f5_combination_conflicts.{png,pdf,txt} and out/f5_pairs.csv.
"""

import collections as C
import csv
import itertools as it
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import DATA, INK2, ORANGE, OUT, PRIMARY, ROOT, bundles, load, report, save

HERE = Path(__file__).parent
SEMVER = Path.home() / "dsh-sandbox/app/node_modules"
OFFICIAL_PATCHES = SEMVER / "@deepseek-ai"
WATERFALL = set("""agent/pre-step agent/request agent/request-error compaction/summary-error approval/request connection/request
fs/edit-intent fs/write-intent internal/config internal/get internal/set internal/update llm/stream loader/patch-context
session-telemetry/record system-prompt/assemble tools/execute tools/post-execute tools/pre-execute tools/ptc-dispatch-log
user-questions/request workspace/session-activity""".split())
PATTERNS = [("1", "lost override"), ("2", "disable vs need"), ("3", "dangling override"), ("4", "no common DSH version"),
            ("5", "different React"), ("6", "swallowed event"), ("7", "agent overlap")]


class JS(str):
    pass


class Loader(yaml.SafeLoader):
    pass


Loader.add_multi_constructor("tag:yaml.org,2002:js", lambda l, s, n: JS(l.construct_scalar(n)) if isinstance(n, yaml.ScalarNode) else None)
Loader.add_multi_constructor("!", lambda l, s, n: JS(l.construct_scalar(n)) if isinstance(n, yaml.ScalarNode) else None)


def parse(text):
    try:
        d = yaml.load(text, Loader=Loader)
    except yaml.YAMLError:
        return []
    return d if isinstance(d, list) else []


def walk_rows(rows, out, depth=0):
    for row in rows or []:
        if not isinstance(row, dict) or "id" not in row and "name" not in row:
            continue
        out.append((str(row.get("id", "")), str(row.get("name", "")), row.get("config"), depth, row.get("disabled")))
        cfg = row.get("config")
        kids = cfg if isinstance(cfg, list) else (cfg.get("plugins") if isinstance(cfg, dict) else None)
        walk_rows(kids, out, depth + 1)


def summarize(docs):
    s = {"inserted": [], "cfg": {}, "disable": {}, "mcp": set(), "preset": set()}
    for doc in docs:
        for op in doc:
            if not isinstance(op, dict):
                continue
            if "insert" in op:
                walk_rows(op.get("insert"), s["inserted"])
            elif "id" in op:
                rid = str(op["id"])
                if op.get("disabled") not in (None, False):
                    s["disable"][rid] = "conditional" if isinstance(op["disabled"], JS) else "always"
                elif "config" in op:
                    try:
                        s["cfg"][rid] = json.dumps(op["config"], sort_keys=True, default=str)
                    except TypeError:          # YAML keys of mixed types (true: ..., 'x': ...)
                        s["cfg"][rid] = repr(op["config"])
    for rid, name, cfg, _, _ in s["inserted"]:
        if name == "@deepseek-ai/dsh-mcp-client" and isinstance(cfg, dict) and cfg.get("serverName"):
            s["mcp"].add(str(cfg["serverName"]))
        if name == "@deepseek-ai/dsh-agent-preset" and rid:
            s["preset"].add(rid)
    s["ins_ids"] = {rid for rid, *_ in s["inserted"] if rid}
    return s


# ---------------------------------------------------------------- official rows (the shipped compositions)
official_ids, official_name = set(), {}
for p in OFFICIAL_PATCHES.glob("*/cordis.patch.yml"):
    for rid, name, *_ in summarize([parse(p.read_text())])["inserted"]:
        official_ids.add(rid)
        official_name[rid] = name
SKILL_READER_IDS = {rid for rid, n in official_name.items() if n == "@deepseek-ai/dsh-skill-filesystem"} | {"skill-filesystem"}

# ---------------------------------------------------------------- bundles
B = {r["html_url"]: r for r in bundles()}
patch = {}
for line in open(DATA / "patches.jsonl"):
    d = json.loads(line)
    if d["html_url"] in B:
        patch[d["html_url"]] = summarize([parse(f.get("text", "")) for f in d.get("files", []) if f.get("status") == "ok"])
manifest = {r["html_url"]: r["manifest"] for r in json.load(open(ROOT / "1_collection/output_sail/dsh_package_json_checked.json"))
            if r["html_url"] in B}


def dsh_claim(m):
    eng = m.get("engines") if isinstance(m.get("engines"), dict) else {}
    if isinstance(eng.get("dsh"), str):
        return [eng["dsh"]]
    peers = m.get("peerDependencies") if isinstance(m.get("peerDependencies"), dict) else {}
    return [str(v) for k, v in peers.items() if k == "@deepseek-ai/dsh" or k.startswith("@deepseek-ai/dsh-")]


def react_major(m):
    for f in ("peerDependencies", "dependencies"):
        v = (m.get(f) or {}).get("react") if isinstance(m.get(f), dict) else None
        if isinstance(v, str):
            g = re.search(r"(\d+)", v)
            return int(g.group(1)) if g else None
    return None


runtime = []
for line in open(DATA / "npm_registry.jsonl"):
    d = json.loads(line)
    if d["name"] == "@deepseek-ai/dsh-app-boot":
        runtime = list(d["versions"])
claims = {u: dsh_claim(m) for u, m in manifest.items()}
uniq = sorted({tuple(c) for c in claims.values() if c})
js = ("const s=require('semver');const i=JSON.parse(require('fs').readFileSync(0));"
      "process.stdout.write(JSON.stringify(i.c.map(rs=>i.v.filter(v=>rs.every(r=>{try{return r.trim()!==''&&"
      "s.satisfies(v,['workspace:^','workspace:~','workspace:*'].includes(r)?v:r,{includePrerelease:true})}catch(e){return false}})))))")
acc = json.loads(subprocess.run(["node", "-e", js], input=json.dumps({"v": runtime, "c": [list(c) for c in uniq]}),
                                capture_output=True, text=True, check=True, env={**os.environ, "NODE_PATH": str(SEMVER)}).stdout)
accepts = {c: set(a) for c, a in zip(uniq, acc)}

events = C.defaultdict(lambda: {"listens": set(), "swallows": set()})
if (OUT / "events.csv").exists():
    for r in csv.DictReader(open(OUT / "events.csv")):
        if r["event"] in WATERFALL:
            e = events[r["bundle_id"]]
            e["listens"].add(r["event"])
            if r["next_param"] == "1" and r.get("mentions_next", "1") == "0":
                e["swallows"].add(r["event"])
skills = C.defaultdict(set)
if (OUT / "skills.csv").exists():
    for r in csv.DictReader(open(OUT / "skills.csv")):
        if not any(seg.startswith(".") for seg in r["path"].split("/")[:-1]):   # .claude/ .agents/ .dsh/: the author's
            skills[r["bundle_id"]].add(r["skill"].strip().lower())               # own coding-agent skills, not shipped


def info(u):
    r, s, m = B[u], patch.get(u), manifest.get(u, {})
    c = tuple(claims.get(u) or ())
    return {"url": u, "id": r["bundle_id"], "name": r["name"], "repo": r["repo"], "s": s,
            "accept": accepts.get(c) if c else None, "react": react_major(m) if r["has_client"] == "True" else None,
            "events": events.get(r["bundle_id"]), "skills": skills.get(r["bundle_id"], set()),
            "ships_skills": int(r["agent_skills"] or 0) > 0}     # configures the skill reader (customSkillDirs, ...)


def conflicts(a, b):
    """Patterns found for A applied before B; each as (pattern, detail)."""
    out = []
    sa, sb = a["s"], b["s"]
    if sa and sb:
        both = set(sa["cfg"]) & set(sb["cfg"])
        for rid in sorted(both):
            if sa["cfg"][rid] != sb["cfg"][rid]:
                out.append(("1", f"both set the config of row '{rid}'"))
        for (xi, x), (yi, y) in (((a, sa), (b, sb)), ((b, sb), (a, sa))):
            own_reader = any(n == "@deepseek-ai/dsh-skill-filesystem" for _, n, *_ in x["inserted"])
            for rid, how in x["disable"].items():
                need = rid in y["cfg"] or rid in y["ins_ids"] or (rid in SKILL_READER_IDS and yi["ships_skills"] and not own_reader)
                if need and rid not in y["disable"]:
                    out.append(("2", f"{xi['name']} disables '{rid}' ({how}), which {yi['name']} relies on"))
        for x, y, first_is_owner in ((sa, sb, True), (sb, sa, False)):
            for rid in sorted((set(y["cfg"]) | set(y["disable"])) & (x["ins_ids"] - official_ids - y["ins_ids"])):
                out.append(("3", f"override of '{rid}', a row only the other inserts"
                                 + ("" if first_is_owner else " -- and it is applied FIRST, so it is skipped")))
        dup = (sa["ins_ids"] & sb["ins_ids"]) - official_ids
        if dup:
            out.append(("0", f"both insert row id(s) {sorted(dup)[:3]}"))
        for kind in ("mcp", "preset"):
            same = sa[kind] & sb[kind]
            if same:
                out.append(("7", f"same {kind} name {sorted(same)[:3]}"))
    if a["accept"] and b["accept"] and not (a["accept"] & b["accept"]):
        out.append(("4", "no DSH release accepted by both"))
    if a["react"] and b["react"] and a["react"] != b["react"]:
        out.append(("5", f"React {a['react']} vs {b['react']}"))
    if a["events"] and b["events"]:
        for x, y in ((a, b), (b, a)):
            ev = x["events"]["swallows"] & y["events"]["listens"]
            if ev:
                out.append(("6", f"{x['name']} may swallow {sorted(ev)[:2]}"))
    if a["skills"] & b["skills"]:
        out.append(("7", f"same skill name {sorted(a['skills'] & b['skills'])[:3]}"))
    return out


# ---------------------------------------------------------------- real pairs (public profiles, in order)
by_name = C.defaultdict(list)
for u, r in B.items():
    by_name[r["name"]].append(u)


def pick(name, linked):
    us = by_name.get(name) or []
    us = [u for u in us if B[u]["repo"] in linked] or us
    return max(us, key=lambda u: int(B[u]["repo_stars"] or 0)) if us else None


real = []
profiles = [p for p in load("profiles.csv") if p["context"] != "test_or_example"]
for p in profiles:
    linked = set(filter(None, p["linked_bundle_repos"].split("|")))
    us = [pick(n, linked) for n in p["third_party_bundles"].split("|") if n]
    us = [u for u in us if u]
    for i, j in it.combinations(range(len(us)), 2):
        if us[i] != us[j]:
            real.append((p["profile_id"], us[i], us[j]))
real_hits = [(pid, a, b, conflicts(info(a), info(b))) for pid, a, b in real]

# ---------------------------------------------------------------- potential pairs (> 10 stars, one record per name)
best = {}
for u, r in B.items():
    if int(r["repo_stars"] or 0) > 10 and u in patch:
        if r["name"] not in best or int(r["repo_stars"]) > int(B[best[r["name"]]]["repo_stars"]):
            best[r["name"]] = u
pool = [info(u) for u in best.values()]
pot = C.Counter()
pot_bundles = C.defaultdict(set)
pot_cross = C.Counter()
examples = C.defaultdict(list)
def is_distribution(x):
    return bool(x["s"]) and sum(1 for _, n, *_ in x["s"]["inserted"] if n.startswith("@deepseek-ai/")) >= 20


dist = {x["id"] for x in pool if is_distribution(x)}
for a, b in it.combinations(pool, 2):
    if a["id"] in dist and b["id"] in dist:
        continue
    found = {p for p, _ in conflicts(a, b)} | {p for p, _ in conflicts(b, a)}
    for p in found:
        pot[p] += 1
        pot_bundles[p] |= {a["id"], b["id"]}
        if a["repo"].split("/")[0].lower() != b["repo"].split("/")[0].lower():
            pot_cross[p] += 1
            if len(examples[p]) < 3:
                detail = next(d for q, d in conflicts(a, b) + conflicts(b, a) if q == p)
                examples[p].append(f"{a['name']} + {b['name']}: {detail}")

multi = {p["profile_id"] for p in profiles if len([n for n in p["third_party_bundles"].split("|") if n]) >= 2}

if __name__ == "__main__":   # figure and report only when run directly; f5 imports the analysis
    # ---------------------------------------------------------------- figure
    rp = C.Counter()
    rprof = C.defaultdict(set)
    for pid, a, b, hs in real_hits:
        for p in {q for q, _ in hs}:
            rp[p] += 1
            rprof[p].add(pid)
    multi = {p["profile_id"] for p in profiles if len([n for n in p["third_party_bundles"].split("|") if n]) >= 2}
    fig, (l, r_) = plt.subplots(1, 2, figsize=(13, 3.8), sharey=True)
    y = np.arange(len(PATTERNS))[::-1]
    labels = [f"{n}. {t}" for n, t in PATTERNS]
    v = [len(rprof[n]) / len(multi) * 100 if multi else 0 for n, _ in PATTERNS]
    l.barh(y, v, color=PRIMARY, height=.6)
    for yy, x, (n, _) in zip(y, v, PATTERNS):
        l.text(x, yy, f" {x:.0f}% ({len(rprof[n])})", va="center", fontsize=8.5, color=INK2)
    l.set_yticks(y)
    l.set_yticklabels(labels, fontsize=9)
    l.set_xlim(0, max(v + [1]) * 1.35)
    l.set_title(f"(a) Real setups: public profiles combining 2+ bundles ({len(multi)})", loc="left", fontsize=10)
    v2 = [len(pot_bundles[n]) / len(pool) * 100 for n, _ in PATTERNS]
    r_.barh(y, v2, color=ORANGE, height=.6)
    for yy, x, (n, _) in zip(y, v2, PATTERNS):
        r_.text(x, yy, f" {x:.0f}% ({pot[n]:,} pairs)", va="center", fontsize=8.5, color=INK2)
    r_.set_xlim(0, max(v2 + [1]) * 1.45)
    r_.set_title(f"(b) Potential: bundles (> 10-star repos, {len(pool):,}) in at least one conflicting pair",
                 loc="left", fontsize=10)
    for ax in (l, r_):
        ax.grid(axis="y", visible=False)
        ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    save(fig, "f5_combination_conflicts")

    with open(OUT / "f5_pairs.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["population", "profile_id", "a", "b", "pattern", "detail"])
        for pid, a, b, hs in real_hits:
            for p, d in hs:
                w.writerow(["real", pid, B[a]["name"], B[b]["name"], p, d])

    # ---------------------------------------------------------------- numbers
    lines = ["Finding 5: conflicts when two upstream bundles are combined", "",
             f"official rows known (shipped compositions): {len(official_ids)} | DSH runtime releases: {len(runtime)} | "
             f"event scan: {'yes' if events else 'NOT YET (patterns 6 and skills of 7 empty)'}",
             f"real: {len(profiles)} profiles, {len(multi)} combine 2+ third-party bundles, {len(real):,} bundle pairs",
             f"potential: {len(pool):,} bundles ({len(dist)} distributions; distribution+distribution pairs left out)", ""]
    for n, t in [("0", "same row id inserted by both (loud)")] + PATTERNS:
        lines.append(f"{n}. {t}: real {rp[n]:,} pairs in {len(rprof[n])} profiles | potential {pot[n]:,} pairs "
                     f"({pot_cross[n]:,} across different owners), {len(pot_bundles[n]):,} of {len(pool):,} bundles involved")
        for e in examples[n]:
            lines.append(f"     e.g. {e}")
    lines += ["", "real examples:"]
    seen = C.Counter()
    for pid, a, b, hs in real_hits:
        for p, d in hs:
            if seen[p] < 3:
                seen[p] += 1
                lines.append(f"  [{p}] {pid}: {B[a]['name']} -> {B[b]['name']}: {d}")
    report("f5_combination_conflicts", lines)
