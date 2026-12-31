"""Finding 2 -- what bundles need beyond npm, whether their code checks it (Opdebeeck et al., SANER 2025,
RQ1/RQ2 adapted to DSH), and the Cordis services they use from other plugins.

Input: out/outside.jsonl (scan_outside.py, sail) and out/official_services.txt (services the DSH source provides:
super(ctx, 'x') / ctx.provide('x') / accessor('x'), DSH copy of 2026-09-01). Population: bundles with code in
common.population().
(a) dependency types outside npm and the share of their bundles whose code checks them
      programs   binary lookup (which / where.exe / command -v ...) or handling ENOENT
      OS         branching on process.platform
      Node       checking process.versions.node
      credential stopping when the variable is missing (if (!process.env.X)); a ?? / || default is not a check
      remote / local services: no check pattern measured
(b) Cordis services: used, declared in inject, used without being declared, provided by another bundle
"""

import collections as C
import csv
import json
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import BLUE, DATA, INK2, OUT, SKY, report, save

X = [r for r in map(json.loads, open(OUT / "outside.jsonl")) if r.get("files_scanned")]
N = len(X)
SQL = {"begin", "commit", "rollback", "if", "true", "test", "echo", "command"}
OS_TOOLS = re.compile(r"^(taskkill|powershell|pwsh|open|ps|cmd|reg|sh|bash|xdg-open|tar|osascript|explorer|schtasks|security|"
                      r"wslpath|wmic|sips|where|netstat|scutil|pgrep|icacls|copy|mkdir|rm|secret-tool|tmux|xcrun|tasklist|"
                      r"systemctl|xattr|cscript|wscript|unzip|gio|ioreg|fc-list|lsof|df|vm_stat|say|which|ssh|curl|scrot|script)"
                      r"(\.exe)?$")
BAD_HOST = re.compile(r"(^|\.)(w3\.org|example\.(com|org)|dsh\.(internal|local|invalid))$|^[^.]+$|^\.+$")
MODEL = re.compile(r"deepseek|openai|anthropic|openrouter|opencode|bigmodel|x\.ai|dashscope|z\.ai|kimi|moonshot|minimax|"
                   r"siliconflow|volces|stepfun|groq|generativelanguage|cloudcode|chatgpt|models\.dev|qoder|codebuddy|"
                   r"workbuddy|copilot|bailian|commandcode|typesafe|huggingface|hf-mirror")
HOSTING = re.compile(r"npmjs|npmmirror|jsdelivr|unpkg|github|gh-proxy|awesome-dsh|dsh-market|mirrors\.")


def program_type(p):
    if p in ("git", "git.exe", "gh"):
        return "git / GitHub CLI"
    if p in ("npm", "pnpm", "npx", "node", "python", "python3", "uvx", "uv", "pip", "dsh", "bun", "yarn"):
        return "Node, Python, or package managers"
    return "OS tools" if OS_TOOLS.match(p) else "other CLIs (ffmpeg, adb, ...)"


def host_type(h):
    return "model providers" if MODEL.search(h) else "code or package hosting" if HOSTING.search(h) else \
        "other web services (search, chat apps, ...)"


need = C.defaultdict(set)
for r in X:
    b = r["bundle_id"]
    for p in r["programs"]:
        if not (p.lower() in SQL or (p.isalpha() and p.isupper()) or len(p) < 2):
            need[("Programs", program_type(p))].add(b)
    for h in r["hosts"]:
        if not BAD_HOST.search(h):
            need[("Remote services", host_type(h))].add(b)
    if r["local_urls"]:
        need[("Local services", "localhost URLs")].add(b)
    if any(re.search(r"TOKEN|KEY|SECRET|PASSWORD", e) for e in r["env"]):
        need[("Credentials", "API keys / tokens in env")].add(b)
    if r["platform"]:
        need[("Platform & runtime", "operating system")].add(b)
    if r["node_version"]:
        need[("Platform & runtime", "Node version")].add(b)
ids = {r["bundle_id"] for r in X}
names = {r["name"] for r in csv.DictReader(open(DATA / "bundles.csv", encoding="utf-8"))}
for r in csv.DictReader(open(OUT / "imports.csv", encoding="utf-8")):
    if r["bundle_id"] in ids and (r["import_code"] != "0" or r["import_client"] != "0"):
        k = "official DSH packages" if r["package"].startswith("@deepseek-ai/") else \
            "other bundles" if r["package"] in names else "npm libraries"
        need[("npm packages", k)].add(r["bundle_id"])
by = {r["bundle_id"]: r for r in X}
CHECK = {"Programs": ["binary_lookup", "enoent"], "Credentials": ["env_check"], "npm packages": ["guarded_import"]}
checked = lambda grp, sub, S: {b for b in S if any(c in by[b]["checks"] for c in
                                                  (["platform_branch"] if sub == "operating system" else
                                                   ["node_version_check"] if sub == "Node version" else CHECK.get(grp, [])))}
outside = set().union(*[v for (g, _), v in need.items() if g not in ("Platform & runtime", "npm packages")])

OFF = set((OUT / "official_services.txt").read_text().split())
PROV = {s for r in X for s in r["provides"]}
SERV = OFF | PROV
use = {r["bundle_id"] for r in X if set(r["services_used"]) & SERV}
inj = {r["bundle_id"] for r in X if r["inject"]}
undecl = {b for b in use if (set(by[b]["services_used"]) & SERV) - set(by[b]["inject"]) - {"logger"}}
other = {r["bundle_id"] for r in X if set(r["services_used"]) & (PROV - OFF)}

# ---------------------------------------------------------------- figure
GROUPS = ["npm packages", "Remote services", "Local services", "Programs", "Credentials", "Platform & runtime"]
rows = []
for g in GROUPS:
    for (gg, sub), S in sorted(need.items(), key=lambda kv: -len(kv[1])):
        if gg == g:
            rows.append((g, sub, S))
SHORT = {"other web services (search, chat apps, ...)": "other web services", "code or package hosting": "code / package hosting",
         "other CLIs (ffmpeg, adb, ...)": "other CLIs (ffmpeg, adb)", "Node, Python, or package managers": "Node / Python / npm",
         "API keys / tokens in env": "API keys / tokens", "localhost URLs": "localhost servers",
         "official DSH packages": "official DSH packages", "npm libraries": "npm libraries", "other bundles": "other bundles"}
HOW = {"npm packages": "guarded import", "Programs": "looks up the program", "Credentials": "stops if missing",
       "operating system": "branches on the OS", "Node version": "checks the version"}
fig, a = plt.subplots(figsize=(9.5, 6.6))
y, labels, ticks, bold = 0, [], [], []
for i, (g, sub, S) in enumerate(rows):
    if i == 0 or rows[i - 1][0] != g:
        ticks.append(y); labels.append(g + ("  (declared in package.json)" if g == "npm packages" else
                                            "  (not declared anywhere)" if i and rows[i - 1][0] == "npm packages" else ""))
        bold.append(True); y += .8
    measured = g not in ("Remote services", "Local services")
    k = len(checked(g, sub, S)) if measured else 0
    a.barh(y, len(S), color=SKY, height=.7)
    if measured:
        a.barh(y, k, color=BLUE, height=.7)
    how = HOW.get(sub, HOW.get(g, ""))
    a.text(len(S) + 8, y, f"{len(S):,} ({len(S) / N:.1%})" + (f"  ·  {k / len(S):.0%} {how}" if measured else ""),
           va="center", fontsize=7.5, color=INK2)
    ticks.append(y); labels.append(SHORT.get(sub, sub)); bold.append(False)
    y += 1
a.set_yticks(ticks)
a.set_yticklabels(labels, fontsize=8.5)
for t, isb in zip(a.get_yticklabels(), bold):
    if isb:
        t.set_fontweight("bold"); t.set_color("black"); t.set_ha("left"); t.set_x(-.33)
a.tick_params(axis="y", length=0)
a.invert_yaxis()
a.set_xlim(0, 1650)
a.set_xlabel(f"bundles (of {N:,} with code)")
a.grid(axis="y", visible=False)
a.set_title("What DSH bundles depend on at run time, and whether their code checks it", loc="left")
a.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=SKY), plt.Rectangle((0, 0), 1, 1, color=BLUE)],
         labels=["bundles that depend on it",
                 "bundles whose code checks it is there before using it\n(e.g., looks up the program, branches on the OS,\n"
                 "wraps the import in try/catch); not measured for services"],
         frameon=True, edgecolor="#cccccc", fontsize=8, loc="center right", bbox_to_anchor=(1, .58))
save(fig, "f2_outside_npm")

# ---------------------------------------------------------------- numbers
L = [f"bundles with code {N:,} | need a program, remote/local service, or credential {len(outside):,} ({len(outside) / N:.1%})"]
for g, sub, S in rows:
    k = len(checked(g, sub, S))
    L.append(f"  {g} / {sub}: {len(S):,} ({len(S) / N:.1%}) | checked {k:,} ({k / len(S):.1%})")
cred = need[("Credentials", "API keys / tokens in env")]
L.append(f"  credentials with a ?? / || default: {sum('env_default' in by[b]['checks'] for b in cred):,}")
L.append(f"guarded import: {sum('guarded_import' in r['checks'] for r in X):,}")
L += [f"services: use {len(use):,} | inject {len(inj):,} | ctx.get {sum('optional_service' in r['checks'] for r in X):,} | "
      f"undeclared {len(undecl):,} ({len(undecl) / len(use):.1%} of users) | other bundle's service {len(other):,}",
      "  undeclared: " + ", ".join(f"{k} {v}" for k, v in C.Counter(
          s for b in undecl for s in (set(by[b]['services_used']) & SERV) - set(by[b]['inject'])).most_common(12)),
      "  other bundles' services: " + ", ".join(f"{k} {v}" for k, v in C.Counter(
          s for b in other for s in set(by[b]['services_used']) & (PROV - OFF)).most_common(10))]
report("f2_outside_npm", L)
