"""Finding 6 -- what bundles change in the built-in behavior of the harness, and to what.

Population: common.population() (repos > 10 stars, one record per name). Each bundle's patch (experiment/RQ3
snapshot, parsed with experiment/RQ4/rq4.ops_of) is read for the steps that change a row DSH ships:
  override  `- id: X` with a config: the built-in plugin stays, with new settings (the "to what" is the config)
  turn off  `- id: X` with disabled: true
  replace   a turned-off built-in plugin whose part the bundle fills with its own plugin (an own insert in the
            same part, e.g. turning off subprocess / fs sandbox and inserting its own fs / subprocess)
Changes are grouped into behaviors (BEHAVIORS: rule on the row id, plus a rule on the new value where it matters).
Output: out/f6_harness_changes.tex (table: behavior, built-in default, what bundles change it to, bundles, example)
and out/f6_harness_changes.txt.
"""

import collections as C
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiment-v2"))
sys.path.insert(0, str(ROOT / "experiment" / "RQ4"))
from common import OUT, population, report  # noqa: E402
import rq4  # noqa: E402
from rq4 import rq3  # noqa: E402

P = population()
by = {r["bundle_id"]: r for r in P.values()}
S = rq3.snapshot()
TOOLS = re.compile(r"^(tool-|command-|plan-mode|workflow-|skill-filesystem$|agent-instructions$)")
ov, off, own = C.defaultdict(dict), C.defaultdict(set), C.defaultdict(list)
for b in by:
    if b not in S:
        continue
    for op in rq4.ops_of(S[b]["patches"].values()):
        for x in op.get("insert") or []:
            if isinstance(x, dict) and not str(x.get("name", "")).startswith("@deepseek-ai/"):
                own[b].append(str(x.get("name", "")) + " " + str(x.get("id", "")))
        if op.get("insert") or not op.get("id"):
            continue
        i = str(op["id"])
        if op.get("disabled") is True:
            off[b].add(i)
        elif isinstance(op.get("config"), dict):
            ov[b][i] = op["config"]

val = lambda b, i, k: str(ov[b].get(i, {}).get(k, ""))
own_has = lambda b, rx: any(re.search(rx, n, re.I) for n in own[b])


def has(b, *ids):
    return any(i in ov[b] or i in off[b] for i in ids)


# (behavior, built-in default, rule -> bundles, "to what" summarizer)
BEHAVIORS = []


def behavior(name, default):
    def deco(f):
        BEHAVIORS.append((name, default, f))
        return f
    return deco


@behavior("Agent identity", "DSH's coding-agent persona")
def _(b):
    if "system-prompt" in ov[b]:
        c = ov[b]["system-prompt"]
        return "own persona, DSH identity removed" if str(c.get("includeHarnessIdentity")) == "False" else "own persona"


@behavior("Default agent", "the standard coding agent")
def _(b):
    for i in ("agent-preset-registry", "agent-presets"):
        if ov[b].get(i, {}).get("default") not in (None, "standard"):
            return "own agent preset as the default"


@behavior("Agent tools", "file, shell, subagent, skill, plan, and todo tools")
def _(b):
    n = sum(bool(TOOLS.match(i)) for i in off[b])
    if n >= 8:
        return "most tools turned off (chat, bot, or role-play agent)"
    if n:
        return "some tools turned off"


@behavior("Context compaction", "built-in compaction")
def _(b):
    if {"compaction-basic", "tool-result-pruner"} & off[b]:
        return "replaced by own compaction" if own_has(b, r"compact|context|memory|prun") else "turned off"


@behavior("Permissions", "workspace-write sandbox, ask before risky actions")
def _(b):
    if not has(b, "permission", "sandbox-policy", "approval"):
        return None
    t = " ".join(json.dumps(ov[b].get(i, {}), default=str) for i in ("permission", "sandbox-policy", "approval"))
    if re.search(r"danger-full-access[^,}]*$|\"mode\": \"danger-full-access\"|\"policy\": \"never\"|defaultPreset\": \"danger", t):
        return "full access without asking"
    return "own permission presets or stricter rules"


@behavior("Execution backend", "local shell, file system, and sandbox")
def _(b):
    if {"subprocess", "fs-sandbox", "bash-sandbox", "pwsh-sandbox", "spill-local"} & off[b]:
        return "replaced by own backend (remote, container, VM)" if own_has(b, r"fs|subprocess|shell|sandbox|exec") \
            else "turned off"


@behavior("Models", "DeepSeek's API and default model")
def _(b):
    if "llm-pi-ai" in ov[b] or "agent-default-model" in ov[b] and val(b, "agent-default-model", "provider") not in ("", "deepseek-official"):
        return "other providers or models (Codex, Grok, Doubao, OpenAI)"
    if {"llm-deepseek", "llm-deepseek-account"} & off[b]:
        return "DeepSeek provider turned off"
    if "llm-deepseek" in ov[b]:
        return "DeepSeek with other settings (endpoint, thinking, retries)"
    if "agent-default-model" in ov[b]:
        return "another DeepSeek model"


@behavior("Web search and fetch", "DeepSeek's search, HTTP fetch")
def _(b):
    if "web" in ov[b]:
        return "own search provider" if val(b, "web", "searchProvider") not in ("", "auto", "deepseek-official") \
            else "other fetch provider or settings"
    if "tool-web" in ov[b] or "tool-web" in off[b] or "web-search-deepseek" in off[b]:
        return "web tool limits changed or turned off"


@behavior("Web access", "local-only web server and UI")
def _(b):
    if has(b, "web-runtime", "connection", "webserver"):
        return "own host, port, or trusted hosts (desktop app, remote access)"


@behavior("Sessions and storage", "sessions and data in the DSH home folder")
def _(b):
    if has(b, "session-persistence-jsonl", "storage-json", "storage-domain", "session-query-sqlite", "workspace",
           "session-projection-cache"):
        return "moved to own folder, SQLite, or memory"


@behavior("Interface", "DSH's sidebar, branding, and settings pages")
def _(b):
    ui = {i for i in off[b] if re.match(r"ui-|directory-picker|web-ui-", i)}
    if ui:
        return "built-in pages replaced by own UI" if own else "built-in pages turned off"


@behavior("Telemetry", "built-in telemetry")
def _(b):
    if {"session-telemetry-otel", "product-analytics", "desktop-product-telemetry"} & off[b] or \
            val(b, "session-telemetry-otel", "mode") == "DISABLED":
        return "turned off"
    if val(b, "session-telemetry-otel", "mode") == "FULL":
        return "sent to own collector"


@behavior("Developer tools", "hot reload, plugin manager tool")
def _(b):
    if {"hmr", "tool-plugin-manager"} & off[b]:
        return "turned off"


res = {name: C.defaultdict(list) for name, _, _ in BEHAVIORS}
for b in by:
    for name, _, f in BEHAVIORS:
        v = f(b)
        if v:
            res[name][v].append(b)
changers = {b for d in res.values() for v in d.values() for b in v}
N = len(by)
stars = lambda b: int(by[b]["repo_stars"] or 0)


def tex(s):
    return s.replace("&", r"\&").replace("%", r"\%").replace("_", r"\_").replace("#", r"\#")


rows = sorted(BEHAVIORS, key=lambda x: -len({b for v in res[x[0]].values() for b in v}))
T = [r"\begin{table*}[t]", r"\centering",
     r"\caption{Built-in behavior of DSH that bundles change, what they change it to, and the number of bundles.}",
     r"\label{tab:f6_harness_changes}", r"\footnotesize", r"\setlength{\tabcolsep}{4pt}",
     r"\begin{tabularx}{\textwidth}{@{}l>{\raggedright\arraybackslash}p{3.5cm}>{\raggedright\arraybackslash}Xr"
     r">{\raggedright\arraybackslash}p{4.4cm}@{}}", r"\toprule",
     r"\textbf{Behavior} & \textbf{Built-in default} & \textbf{Changed to} & \textbf{\#} & \textbf{Example} \\", r"\midrule"]
L = [f"Finding 6: built-in behavior bundles change (repos > 10 stars) | bundles {N:,} | change >= 1 behavior "
     f"{len(changers):,} ({len(changers) / N:.1%})", ""]
for name, default, _ in rows:
    total = {b for v in res[name].values() for b in v}
    if not total:
        continue
    L.append(f"{name} ({len(total)}): default = {default}")
    first = True
    for v, bs in sorted(res[name].items(), key=lambda kv: -len(kv[1])):
        ex = by[max(bs, key=stars)]["name"]
        ex = ex if len(ex) <= 30 else ex[:28] + '...'
        L.append(f"  -> {v}: {len(bs)} | e.g. " + ", ".join(by[b]["name"] for b in sorted(bs, key=stars, reverse=True)[:5]))
        T.append(rf"{tex(name) if first else ''} & {tex(default) if first else ''} & {tex(v)} & {len(bs)} & "
                 rf"{{\scriptsize\texttt{{{tex(ex)}}}}} \\")
        first = False
    T.append(r"\midrule")
T[-1] = r"\bottomrule"
T += [r"\end{tabularx}", r"\end{table*}"]
(OUT / "f6_harness_changes.tex").write_text("\n".join(T) + "\n")
report("f6_harness_changes", L)
