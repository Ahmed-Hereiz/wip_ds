"""Services, a closer look: what bundles build with DSH's services (exploration, not yet a paper figure).

Inputs
  data/official_services_full.csv     every DSH service, host and client (official_services_full.py)
  data/official_service_members.csv   the declared interface of each service (official_service_members.py)
  out/layers.jsonl                    inject, ctx keys, provides per bundle (scan_layers.py)
  out/services.jsonl                  members each bundle calls or reads on a service (scan_services.py)
Sections
  1 use       services used, host vs client, by bundle and by repository
  2 members   share of each service's public interface that bundles use; non-public and undeclared members
  3 how       what bundles do with a service: register into it, read from it, make it act, subscribe to it
  4 remote    host services the browser client calls through ctx.remote
  5 own       services bundles provide themselves, who uses them, and the capabilities several repos rebuild
  6 declare   services read without being declared in inject
Output: out/services_deep.txt, out/services_deep.json
"""

import collections as C
import contextlib
import csv
import io
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[0]))
with contextlib.redirect_stdout(io.StringIO()):
    import layers  # noqa: E402

F = layers.facts()
CODE = {L["bundle_id"]: L for L in map(json.loads, open(HERE / "out" / "layers.jsonl"))}
SV = {L["bundle_id"]: L for L in map(json.loads, open(HERE / "out" / "services.jsonl"))}
FULL = {r["service"]: r for r in csv.DictReader(open(HERE / "data" / "official_services_full.csv"))}
for s in ("settings", "agentDefaultModel", "configEditor"):           # in the catalog, provided by a plain object
    FULL.setdefault(s, {"service": s, "side": "host", "role": layers.SERVICES[s]["role"], "packages": ""})
CORDIS = {"reflect", "fiber", "registry", "events", "loader", "logger", "timer", "get", "set", "provide", "accessor",
          "mixin", "runtime", "effect", "inject", "plugin", "on", "once", "parallel", "emit", "serial", "bail",
          "waterfall", "root", "scope", "state", "signal", "name", "baseUrl"}
PUB, DECL = C.defaultdict(set), C.defaultdict(set)
for r in csv.DictReader(open(HERE / "data" / "official_service_members.csv")):
    DECL[r["service"]].add(r["member"])
    if r["public"] == "True" and r["member"] != "Config":
        PUB[r["service"]].add(r["member"])
GENERIC = {"length", "map", "filter", "push", "some", "find", "has", "values", "join", "js", "json", "forEach", "then",
           "size", "keys"}
REG = re.compile(r"^(register\w*|guard|restrict|section|add\w*|define\w*|mount\w*|tap\w*|install\w*|provide\w*|use|"
                 r"inject|bind)$")
SUB = re.compile(r"^(subscribe|on[A-Z]\w*|watch\w*|observe\w*|whileServed)$")
READ = re.compile(r"^(get\w*|list\w*|find\w*|resolve\w*|snapshot|describe\w*|current\w*|entries\w*|has\w*|is[A-Z]\w*|"
                  r"search|lookup|schemas|stat|lstat|read\w*|state\w*|spec|port|host|protocol|binding|scope\w*|version|"
                  r"info|inspect\w*|panelInfo|composedPreset|serviceFor|selection|stateOf|exists|contains|processPath\w*|"
                  r"fileUrl|authenticatedUrl|url|imageLimits|providerName|executionMode|sessionOf|subagentAddress|"
                  r"retainInfo)$")
kind = lambda m: "register" if REG.match(m) else "subscribe" if SUB.match(m) else "read" if READ.match(m) else "act"
THEMES = [  # capability themes of the services bundles provide, from the service name and the bundle description
    ("memory and knowledge", r"memor|knowledge|remember|recall|starmap|autodream|cortex|embedding"),
    ("agent teams and agent protocols", r"team|a2a|acp|agentprovider|agents?anywhere|expert|squad|supervisor|mesh"),
    ("remote access and messaging", r"ssh|remote|bridge|lark|wechat|wework|channel|notifier|interconnect|mobile|phone"),
    ("desktop, terminal and UI shells", r"desktop|tui|electron|window|sidebar|workbench|shell|skin|theme|panel|canvas"),
    ("accounts, auth and usage", r"auth|account|login|credential|vault|balance|billing|cost|usage|subscription|token"),
    ("MCP, skills and plugin management", r"mcp|skill|plugins|extension|capabilit|shop|market|preset"),
    ("files, git and editors", r"file|git|worktree|editor|vscode|monaco|folder|snap|rewind|backup|diff|review"),
]
ids = [b for b in F if F[b]["has_code"]]
repos = {F[b]["repo"] for b in ids}
L, J = [], {}
pct = lambda a, b: f"{a:,}/{b:,} ({a / b:.1%})" if b else "0"

# 1 use -----------------------------------------------------------------------------------------------------------
use = {b: (set(CODE[b]["inject"]) | set(CODE[b]["ctx_keys"])) & set(FULL) for b in ids}
side = lambda s: FULL[s]["side"]
by_s = C.Counter(s for b in ids for s in use[b])
by_r = C.Counter(s for r in repos for s in set().union(*[use[b] for b in ids if F[b]["repo"] == r]))
split = C.Counter(("host" if any(side(s) == "host" for s in use[b]) else "") +
                  ("+client" if any(side(s) == "client" for s in use[b]) else "") or "none" for b in ids)
nside = C.Counter(v["side"] for v in FULL.values())
L += [f"1 USE | bundles with code {len(ids):,} in {len(repos):,} repositories | DSH services {len(FULL)} "
      f"(host {nside['host']}, client {nside['client']})",
      f"  use any service: {pct(sum(1 for b in ids if use[b]), len(ids))} | host only {split['host']}, client only "
      f"{split['+client']}, both {split['host+client']}, none {split['none']}",
      f"  services used by >=1 bundle: {len(by_s)}/{len(FULL)} | host {sum(side(s) == 'host' for s in by_s)}/{nside['host']}, "
      f"client {sum(side(s) == 'client' for s in by_s)}/{nside['client']}",
      "  top (bundles / repositories): " + ", ".join(f"{s} [{side(s)}] {v}/{by_r[s]}" for s, v in by_s.most_common(20)),
      "  never used: " + ", ".join(sorted(s for s in FULL if s not in by_s))]

# 2 members -------------------------------------------------------------------------------------------------------
mem, remote = C.defaultdict(lambda: C.defaultdict(set)), C.defaultdict(set)
for b in ids:
    for c in SV.get(b, {}).get("calls", []):
        s, m = c.split(".", 1)
        m = m.rstrip("()")
        if s == "remote":
            remote[m].add(b)
        elif s in FULL and m not in GENERIC:
            mem[s][m].add(b)
tp, up = sum(len(PUB[s]) for s in FULL), sum(len(set(mem[s]) & PUB[s]) for s in FULL)
L += ["", f"2 MEMBERS | public members of DSH services {tp} | used by >=1 bundle {pct(up, tp)}"]
for sd in ("host", "client"):
    ss = [s for s in FULL if side(s) == sd]
    L.append(f"  {sd}: {pct(sum(len(set(mem[s]) & PUB[s]) for s in ss), sum(len(PUB[s]) for s in ss))}")
L.append("  per service (bundles calling a member | public members used | top members):")
for s in sorted(mem, key=lambda s: -len(set().union(*mem[s].values())))[:25]:
    nb = len(set().union(*mem[s].values()))
    top = sorted(mem[s], key=lambda m: -len(mem[s][m]))[:5]
    L.append(f"    {s} [{side(s)}] {nb} | {len(set(mem[s]) & PUB[s])}/{len(PUB[s])} | "
             + ", ".join(f"{m} {len(mem[s][m])}" for m in top))
nonpub = {(s, m): bs for s in mem for m, bs in mem[s].items() if m in DECL[s] and m not in PUB[s]}
undecl = {(s, m): bs for s in mem for m, bs in mem[s].items() if PUB[s] and m not in DECL[s]}
fl = lambda d: set().union(*d.values()) if d else set()
L += [f"  non-public members (_x, private, protected) used by {len(fl(nonpub))} bundles: "
      + ", ".join(f"{s}.{m} {len(v)}" for (s, m), v in sorted(nonpub.items(), key=lambda t: -len(t[1]))[:10]),
      f"  members not in the declared type used by {len(fl(undecl))} bundles: "
      + ", ".join(f"{s}.{m} {len(v)}" for (s, m), v in sorted(undecl.items(), key=lambda t: -len(t[1]))[:15])]

# 3 how -----------------------------------------------------------------------------------------------------------
bk = C.defaultdict(set)
kc = C.defaultdict(C.Counter)
for s in mem:
    for m, bs in mem[s].items():
        for b in bs:
            bk[b].add(kind(m))
        kc[kind(m)][f"{s}.{m}"] += len(bs)
n3 = len(bk)
L += ["", f"3 HOW | bundles calling a member of a DSH service {n3:,}"]
for k in ("register", "read", "act", "subscribe"):
    L.append(f"  {k}: {pct(sum(k in v for v in bk.values()), n3)} | top " +
             ", ".join(f"{x} {v}" for x, v in kc[k].most_common(10)))
L.append(f"  only register into DSH's services: {pct(sum(v == {'register'} for v in bk.values()), n3)}")

# 4 remote --------------------------------------------------------------------------------------------------------
L += ["", f"4 REMOTE | bundles whose browser code calls a host service through ctx.remote: {len(fl(remote))} | "
      + ", ".join(f"{m} {len(v)}" for m, v in sorted(remote.items(), key=lambda t: -len(t[1]))[:15])]

# 5 own -----------------------------------------------------------------------------------------------------------
own = C.defaultdict(set)
for b in ids:
    for s in set(CODE[b]["provides"]) - set(FULL) - CORDIS:
        own[s].add(b)
reads = C.defaultdict(set)
for b in ids:
    for s in set(CODE[b]["inject"]) | set(CODE[b]["ctx_keys"]):
        reads[s].add(b)
prov_b = fl(own)
other = {s for s, bs in own.items() if reads[s] - bs}
other_repo = {s for s, bs in own.items()
              if {F[c]["repo"] for c in reads[s] - bs} - {F[p]["repo"] for p in bs}}
L += ["", f"5 OWN | bundles providing services of their own {pct(len(prov_b), len(ids))} in "
      f"{len({F[b]['repo'] for b in prov_b})} repositories | service names {len(own)}",
      f"  used by another bundle {len(other)}, by another repository {len(other_repo)}: " + ", ".join(sorted(other_repo)),
      f"  provided by >1 repository: " + ", ".join(f"{s} {len({F[b]['repo'] for b in bs})}" for s, bs in
                                                 sorted(own.items(), key=lambda t: -len({F[b]['repo'] for b in t[1]}))
                                                 if len({F[b]['repo'] for b in bs}) > 1)]
pr = {}
for s, bs in own.items():
    for b in bs:
        pr.setdefault(F[b]["repo"], set()).add(s)
per_repo = C.Counter(len(v) for v in pr.values())
L.append(f"  services per providing repository: 1: {per_repo[1]}, 2-4: {sum(per_repo[k] for k in (2, 3, 4))}, "
         f">=5: {sum(v for k, v in per_repo.items() if k >= 5)}")
DESC = {r["bundle_id"]: (r["description"] or "") for r in csv.DictReader(open(layers.ROOT / "data" / "bundles.csv",
                                                                               encoding="utf-8"))}
theme_repos = C.defaultdict(set)
for r, names in pr.items():
    text = " ".join(names)                     # service names only: descriptions all say "plugin", "panel", ...
    for t, rx in THEMES:
        if re.search(rx, text, re.I):
            theme_repos[t].add(r)
L.append("  capability themes (repositories, from service names, keyword match, to be checked by hand; one repository can have several): "
         + ", ".join(f"{t} {len(theme_repos[t])}" for t, _ in THEMES))

# 6 declare -------------------------------------------------------------------------------------------------------
und = C.Counter()
ub = set()
for b in ids:
    acc, dec = set(CODE[b]["ctx_keys"]) & set(FULL), set(CODE[b]["inject"]) & set(FULL)
    for s in acc - dec:
        und[s] += 1
        ub.add(b)
L += ["", f"6 DECLARE | bundles reading a DSH service they do not declare in inject: {pct(len(ub), len(ids))} | "
      + ", ".join(f"{s} {v}" for s, v in und.most_common(12))]

J = {"use": dict(by_s), "use_repos": dict(by_r), "members": {s: {m: len(v) for m, v in d.items()} for s, d in mem.items()},
     "public": {s: sorted(v) for s, v in PUB.items()}, "remote": {m: len(v) for m, v in remote.items()},
     "own": {s: sorted(v) for s, v in own.items()}, "how": {b: sorted(v) for b, v in bk.items()}}
(HERE / "out" / "services_deep.txt").write_text("\n".join(L) + "\n")
json.dump(J, open(HERE / "out" / "services_deep.json", "w"), indent=1)
print("\n".join(L))
