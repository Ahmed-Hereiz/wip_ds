"""Registrations and events, a closer look (from out/layers.jsonl, no new scan).

F9 registrations: for each kind of item, the bundles that register it, split into
  adds new          a new item next to DSH's (tools, routes, UI cells, commands, skills, model providers, ...)
  instructs model   a section of the system prompt DSH sends the model (systemPrompt.section)
  changes DSH       changes how DSH's own items behave: re-renders tool calls (slot tool.call.toolview), guards or
                    restricts tool calls, replaces DSH's main screen (slot main), rewrites DSH's web page
                    (webServer.tapIndex / registerFallback)
  (b) where in DSH's web UI bundles put their cells (first part of the slot name).
F10 events: for each change-capable DSH event (waterfall/serial/bail), the bundles that listen to it, by the
  strongest thing their listeners do: decides or stops the chain > changes the value > passes on > only observes.
  layers.jsonl reads next() as the 2nd parameter; for 5 events it is the 3rd (scan_layers.py is fixed, but the
  clones are not on this machine to rescan), so their next() flags are ignored: "stops" is a lower bound.
Output: out/f9_registrations.{png,pdf}, out/f10_event_actions.{png,pdf}, out/f9_regs_events.txt, out/f9_stop_chain.csv
"""
import json, csv, collections, os
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

H = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(f"{H}/out/layers.jsonl")]
N = 1914
mode = {r["event"]: r["mode"] for r in csv.DictReader(open(f"{H}/data/official_events.csv"))}
dsh_svcs = {r["service"] for r in csv.DictReader(open(f"{H}/data/official_services.csv"))}
BLUE, ORANGE, SKY, GREEN, VERM, PURPLE, GREY = "#0072B2", "#E69F00", "#56B4E9", "#009E73", "#D55E00", "#CC79A7", "#BBBBBB"
INK, MUTED = "#222222", "#666666"
plt.rcParams.update({"font.size": 8, "axes.edgecolor": MUTED, "xtick.color": MUTED, "ytick.color": INK,
                     "axes.labelcolor": MUTED})
out = []
p = lambda *a: out.append(" ".join(str(x) for x in a))

# ---------------- registrations
ADD = {"tools.register": "tools", "webServer.register": "HTTP routes", "webServer.registerUpgrade": "HTTP routes",
       "skills.register": "skills", "skills.registerProvider": "skills",
       "llm.registerAdapter": "model providers", "llm.registerConfigurableProviders": "model providers",
       "llm.registerModelDiscovery": "model providers", "commands.register": "commands",
       "web.registerSearchProvider": "web search / fetch", "web.registerFetchProvider": "web search / fetch",
       "agentPresets.register": "agent presets", "agentPresets.mount": "agent presets",
       "settings.register": "settings pages", "settings.section": "settings pages"}
CHANGE = {"tools.guard": "guard tool calls", "tools.restrict": "restrict tools",
          "webServer.tapIndex": "rewrite DSH's web page", "webServer.registerFallback": "rewrite DSH's web page"}
CHANGE_SLOT = {"tool.call.toolview": "re-render tool calls", "main": "replace DSH's main screen"}
item = collections.defaultdict(set); group = {}
for r in rows:
    b = r["bundle_id"]
    for c in r["registers"]:
        if c.split(".")[0] not in dsh_svcs: continue
        if c in CHANGE: lab, g = CHANGE[c], "changes DSH"
        elif c == "systemPrompt.section": lab, g = "system prompt sections", "instructs model"
        else: lab, g = ADD.get(c, "other"), "adds new"
        item[lab].add(b); group[lab] = g
    for s in r["slots"]:
        n = s.split("#")[0]
        if n in CHANGE_SLOT: lab, g = CHANGE_SLOT[n], "changes DSH"
        else: lab, g = "UI cells", "adds new"
        item[lab].add(b); group[lab] = g
by_g = collections.defaultdict(set)
for lab, bs in item.items(): by_g[group[lab]] |= bs
anyreg = set().union(*by_g.values())
only_add = by_g["adds new"] - by_g["instructs model"] - by_g["changes DSH"]
steer = by_g["instructs model"] | by_g["changes DSH"]
p(f"REGISTRATIONS (incl. UI cells) | bundles registering: {len(anyreg)} ({len(anyreg)/N:.1%})")
for g in ("adds new", "instructs model", "changes DSH"): p(f"  {g:16s} {len(by_g[g]):4d} ({len(by_g[g])/N:.1%})")
p(f"  only add: {len(only_add)} ({len(only_add)/N:.1%}) | instruct the model or change DSH's items: {len(steer)} ({len(steer)/N:.1%})")
for lab in sorted(item, key=lambda l: -len(item[l])): p(f"    {lab:26s} {group[lab]:16s} {len(item[lab])}")

DSH_AREAS = {"settings": "settings", "conversation": "conversation", "sidebar": "sidebar", "shell": "app shell",
             "plugins": "plugin manager", "tool": "tool calls", "main": "main screen", "web-ui": "app shell", "root": "app shell"}
area = collections.defaultdict(set)
for r in rows:
    for s in r["slots"]:
        area[DSH_AREAS.get(s.split("#")[0].split(".")[0], "bundles' own slots")].add(r["bundle_id"])
p("  UI areas (bundles):", {a: len(v) for a, v in sorted(area.items(), key=lambda x: -len(x[1]))})

GCOL = {"adds new": BLUE, "instructs model": ORANGE, "changes DSH": VERM}
fig, a = plt.subplots(figsize=(4.6, 3.0))
labs = [l for l in item if l != "other"]
labs.sort(key=lambda l: (["adds new", "instructs model", "changes DSH"].index(group[l]), -len(item[l])))
labs = labs[::-1]
a.barh(labs, [len(item[l]) for l in labs], color=[GCOL[group[l]] for l in labs], height=0.7)
for i, l in enumerate(labs): a.text(len(item[l]) + 6, i, str(len(item[l])), va="center", fontsize=7, color=INK)
a.set_xlabel("bundles"); a.set_xlim(0, max(len(v) for v in item.values()) * 1.15)
LEG = {"adds new": "adds a new item", "instructs model": "adds to the system prompt",
       "changes DSH": "changes DSH's own items"}
a.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=GCOL[g]) for g in GCOL],
         labels=[f"{LEG[g]} ({len(by_g[g])} bundles)" for g in GCOL], fontsize=7, frameon=False, loc="lower right")
a.spines[["top", "right"]].set_visible(False); a.tick_params(axis="y", length=0)
a.xaxis.grid(True, color="#E5E5E5", linewidth=0.6); a.set_axisbelow(True)
for ext in ("png", "pdf"): fig.savefig(f"{H}/out/f9_registrations.{ext}", dpi=220, bbox_inches="tight")

# ---------------- events
NEXT3 = {"system-prompt/assemble", "tools/post-execute", "connection/request", "fs/edit-intent", "fs/write-intent"}
CAT = ["decides or stops", "changes value", "passes on", "only observes"]
EXPLAIN = {"decides or stops": "Decides: blocks, asks, or stops the chain",
           "changes value": "Rewrites: returns a changed value",
           "passes on": "Passes on: calls next() unchanged",
           "only observes": "Watches: returns nothing"}
def cat(ev, tn, cn, d, v):
    if ev in NEXT3: tn = cn = False
    if (tn and not cn) or d: return "decides or stops"
    if v: return "changes value"
    if tn and cn: return "passes on"
    return "only observes"
bev = collections.defaultdict(dict); stops = []
for r in rows:
    for ev, tn, cn, d, v in r["handlers"]:
        if mode.get(ev) not in ("waterfall", "serial", "bail"): continue
        k = cat(ev, tn, cn, d, v)
        if tn and not cn and ev not in NEXT3: stops.append((r["bundle_id"], ev))
        old = bev[ev].get(r["bundle_id"])
        if old is None or CAT.index(k) < CAT.index(old): bev[ev][r["bundle_id"]] = k
per_b = collections.defaultdict(set)
for ev, d in bev.items():
    for bb, k in d.items(): per_b[bb].add(k)
strongest = collections.Counter(next(c for c in CAT if c in ks) for ks in per_b.values())
p(f"\nEVENTS | bundles with a readable listener on a change-capable event: {len(per_b)}")
for c in CAT: p(f"  {c:17s} strongest {strongest[c]:4d} ({strongest[c]/len(per_b):.1%})")
act = strongest["decides or stops"] + strongest["changes value"]
p(f"  return a value/decision or stop the chain: {act} ({act/N:.1%} of all bundles)")
p(f"  stop the chain (lower bound): {len(stops)} listeners in {len({x for x,_ in stops})} bundles", dict(collections.Counter(e for _, e in stops)))
top = sorted(bev, key=lambda e: -len(bev[e]))[:12]
for e in top: p(f"    {e:28s} {mode[e]:9s} {len(bev[e]):3d}", dict(collections.Counter(bev[e].values())))
with open(f"{H}/out/f9_stop_chain.csv", "w") as f:
    w = csv.writer(f); w.writerow(["bundle_id", "event"]); w.writerows(sorted(set(stops)))
open(f"{H}/out/f9_regs_events.txt", "w").write("\n".join(out) + "\n"); print("\n".join(out))

CCOL = {"decides or stops": VERM, "changes value": ORANGE, "passes on": SKY, "only observes": GREY}
fig, ax = plt.subplots(figsize=(6.0, 2.7))
ev = top[::-1]
left = [0] * len(ev)
for c in CAT:
    vals = [sum(1 for k in bev[e].values() if k == c) for e in ev]
    ax.barh(ev, vals, left=left, color=CCOL[c], height=0.7, edgecolor="white", linewidth=0.8,
            label=EXPLAIN[c])
    left = [l + v for l, v in zip(left, vals)]
for i, e in enumerate(ev):
    ax.text(left[i] + 2, i, f"{len(bev[e])}", va="center", fontsize=7, color=INK)
ax.set_yticks(range(len(ev)), ev, fontfamily="monospace", fontsize=7)
ax.set_xlabel("bundles listening")
ax.set_xlim(0, max(left) * 1.08)
ax.legend(fontsize=7, frameon=False, loc="lower right", handlelength=1.2, labelspacing=0.5)
ax.spines[["top", "right"]].set_visible(False); ax.tick_params(axis="y", length=0)
ax.xaxis.grid(True, color="#E5E5E5", linewidth=0.6); ax.set_axisbelow(True)
for ext in ("png", "pdf"): fig.savefig(f"{H}/out/f10_event_actions.{ext}", dpi=220, bbox_inches="tight")
