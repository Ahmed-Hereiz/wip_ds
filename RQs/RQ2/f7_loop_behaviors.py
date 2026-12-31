"""Draft finding -- what bundle code does at each moment of the agent loop: does it change the agent's behavior, or only
watch it?

Input: out/handlers.jsonl (scan_handlers.py, sail): the body of every listener a bundle registers on an agent-loop
event, and every tools.guard. Population: common.population(). Each handler is assigned to a MOMENT by its event
and to an ACTION by the first matching rule (regex on its body); a bundle counts once per moment and action.
Rules are a first pass, to be checked on a manual sample.
"""

import collections as C
import json
import re
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import BLUE, GREY, INK2, ORANGE, OUT, SKY, VERMILION, GREEN, PURPLE, report, save, population

MOMENT = [  # (moment, event regex)
    ("Before a tool runs", r"^(tools/pre-execute|guard|restrict)$"),
    ("Approval request", r"^approval/request$"),
    ("While a tool runs", r"^tools/execute$"),
    ("After a tool runs", r"^tools/(post-execute|result)$"),
    ("Before each step", r"^agent/pre-step$"),
    ("Prompt assembly", r"^system-prompt/assemble$"),
    ("Model request", r"^(agent/request|llm/stream|llm/adapters-updated|agent/assemble-request|llm/retry)$"),
    ("End of a turn", r"^(agent/turn-stopping|turn/)"),
]
OBSERVE = "only watches (log, mirror, notify, record)"
ACTIONS = {  # moment -> [(action, regex)], first match wins; otherwise OBSERVE
    "Before a tool runs": [
        ("blocks the call", r"kind:\s*['\"](deny|reject)['\"]|return\s+[`'\"][^`'\"]{6,}|return\s+\w*(reason|refus|deny)\w*\("),
        ("asks the user first", r"kind:\s*['\"]ask['\"]"),
        ("rewrites the call", r"arguments\s*[:=]|\bargs\s*=|name:\s*\w|input\s*=|redirect|retarget")],
    "Approval request": [
        ("sends it to a chat app or remote client", r"bridge|park|remote|wechat|qq|dingtalk|feishu|telegram|slack|lark|"
                                                    r"wework|send|push|notify\w*\(|onApproval|receivePermission"),
        ("approves automatically", r"allowed(-once|-always)?['\"]|approve"),
        ("refuses or cancels", r"['\"](denied|cancelled|unavailable)['\"]")],
    "While a tool runs": [
        ("changes the result", r"content:\s*\[|error:\s*\{|rewrite\w*\(|return\s*\{\s*\.\.\.result"),
        ("wraps the run (checkpoint, track)", r"capture|checkpoint|track|waiter|await next\(\)")],
    "After a tool runs": [
        ("adds context for the model", r"additionalContexts|inject|system-reminder|note"),
        ("changes the result", r"content\s*[:=]|text\s*=|shaper|decision\.content|return\s*\{\s*\.\.\.decision")],
    "Before each step": [
        ("injects messages (memory, rules, reminders)", r"messages\s*:|\.messages\b|inject|system-reminder|unshift|push\("),
        ("changes the tools", r"restrict|tools\.|selected|ensure\w*Tools")],
    "Prompt assembly": [
        ("changes the tool list", r"tools\s*:|tools\.filter|\.tools\b"),
        ("adds or replaces prompt sections", r"sections|persona|prompt|text\s*:")],
    "Model request": [
        ("routes to another model or backend", r"provider\s*:|model\s*:|applyModelOverride|adapter\.stream|"
                                               r"ctx\.llm\.stream|route|selection"),
        ("rewrites the messages sent", r"redact|messages\s*=|rewrite|system\s*=|inject"),
        ("retries or repairs the response", r"retry|repair|fallback")],
    "End of a turn": [
        ("keeps the agent working", r"inject|continue|steer|remind|inbox|guardSilent"),
        ("saves memory or results", r"capture|writeback|memory|remember|store|save|enqueue")],
}

P = population()
ids = {r["bundle_id"] for r in P.values()}
H = [h for h in map(json.loads, open(OUT / "handlers.jsonl")) if h["bundle_id"] in ids]
res = C.defaultdict(lambda: C.defaultdict(set))
ex = C.defaultdict(lambda: C.defaultdict(list))
for h in H:
    m = next((m for m, rx in MOMENT if re.search(rx, h["event"])), None)
    if m is None:
        continue
    body = h["body"]
    a = next((a for a, rx in ACTIONS[m] if re.search(rx, body, re.I)), OBSERVE)
    res[m][a].add(h["bundle_id"])
    ex[m][a].append(h)
hook = {b for d in res.values() for s in d.values() for b in s}
change = {b for d in res.values() for a, s in d.items() if a != OBSERVE for b in s}
N = len(ids)

# ---------------------------------------------------------------- figure
COL = [VERMILION, ORANGE, PURPLE, GREEN]
fig, ax = plt.subplots(figsize=(11, 6.8))
y, ticks, labels, bold = 0, [], [], []
for m, _ in MOMENT:
    if not res[m]:
        continue
    tot = len(set().union(*res[m].values()))
    ticks.append(y); labels.append(f"{m} ({tot} bundles)"); bold.append(True); y += .8
    for k, (a, _) in enumerate(ACTIONS[m] + [(OBSERVE, None)]):
        v = len(res[m].get(a, ()))
        if not v:
            continue
        ax.barh(y, v, color=GREY if a == OBSERVE else COL[k], height=.7)
        ax.text(v + 1.5, y, f"{v}", va="center", fontsize=7.5, color=INK2)
        ticks.append(y); labels.append(a); bold.append(False)
        y += 1
    y += .2
ax.set_yticks(ticks)
ax.set_yticklabels(labels, fontsize=8.3)
for t, b in zip(ax.get_yticklabels(), bold):
    if b:
        t.set_fontweight("bold"); t.set_color("black")
ax.tick_params(axis="y", length=0)
ax.invert_yaxis()
ax.set_xlabel("bundles")
ax.grid(axis="y", visible=False)
ax.set_title(f"What bundle code does at each moment of the agent loop\n({len(change)} of {len(hook)} bundles that hook "
             f"the loop change its behavior)", loc="left", fontsize=9.5)
save(fig, "f7_loop_behaviors")

# ---------------------------------------------------------------- numbers + examples
names = {r["bundle_id"]: r["name"] for r in P.values()}
L = [f"bundles {N:,} | hook the agent loop {len(hook):,} ({len(hook) / N:.1%}) | change its behavior {len(change):,} "
     f"({len(change) / N:.1%}; {len(change) / len(hook):.1%} of hookers)", ""]
for m, _ in MOMENT:
    if not res[m]:
        continue
    L.append(f"{m}: {len(set().union(*res[m].values()))}")
    for a, s in sorted(res[m].items(), key=lambda kv: -len(kv[1])):
        L.append(f"  {a}: {len(s)} | e.g. " + ", ".join(sorted({names[h['bundle_id']] for h in ex[m][a]})[:6]))
report("f7_loop_behaviors", L)
