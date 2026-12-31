"""Shared loader for the conflict findings: what each bundle sets in each layer, what DSH itself sets, and helpers to
find collisions between a bundle and DSH, and between two bundles.

Population: common.population() (repos > 10 stars, one record per name; 1,914 bundles).
Bundle vs bundle: only pairs of bundles from different repositories, as bundles of one repository are often
variants of the same customization (e.g. 152 skins of one theme repository) that are not installed together.

Inputs
  bundle patches          experiment/RQ3 snapshot, parsed with the v1 patch parser
  ../RQ1/out/layers.jsonl what each bundle's loaded code provides, extends, injects; tool names, routes, UI cells;
                          one record per listener (event, takes next, calls next, returns a decision, returns a value)
  ../RQ1/data/*           DSH's services, events, rows, service classes (end of collection)
  data/dsh_*.patch.yml    DSH's base and web-app patches (and web-app's preset patches) at the same commit
  data/dsh_web_default_config.yml  DSH's composed web profile without a user layer (on / off of every row)
  out/names.jsonl         command and skill names bundles register, and more tool / route / UI cell names
                          (scan_names.py; unioned with layers.jsonl)
  data/official_names.jsonl  the same names in DSH's own packages (scan_names.py --official)
  experiment-v2/RQ2/out/skills.csv     SKILL.md files in bundles (dot-folders such as .claude/ left out)
"""

import collections as C
import csv
import itertools as it
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "RQ1"))
import layers  # noqa: E402  (also puts experiment-v3 and experiment/RQ4 on sys.path)
from common import population  # noqa: E402
import rq4  # noqa: E402
from rq4 import rq3  # noqa: E402

DATA, OUT = HERE / "data", HERE / "out"
P = population()
BY = {r["bundle_id"]: r for r in P.values()}
N = len(BY)
REPO = {b: r["repo"] for b, r in BY.items()}
NAME = {b: r["name"] for b, r in BY.items()}
FACTS = layers.facts()
SNAP = rq3.snapshot()


# ---------------------------------------------------------------- DSH's own settings per row
# base, then web-app with the four preset patches its package.json lists (dsh.bundle.patch), in that order
def dsh_rows():
    rows = {}
    files = ["base", "web-app"] + [f"web-app-preset-{x}" for x in ("standard", "ptc", "minimal", "cordis")]
    for layer in files:
        for op in rq3.parse((DATA / f"dsh_{layer}.patch.yml").read_text()):
            if not isinstance(op, dict):
                continue
            for e, _, via in rq3.walk(op.get("insert") or []):
                if via != "preset" and isinstance(e, dict) and e.get("id"):
                    rows[str(e["id"])] = e.get("config") if isinstance(e.get("config"), dict) else {}
            if op.get("id") and not op.get("insert") and isinstance(op.get("config"), dict):
                rows[str(op["id"])] = op["config"]
    return rows


DSH_CONFIG = dsh_rows()


def dsh_state():
    """On / off of each row in DSH's composed web profile (`dsh web --dump-default-config`, DSH 0.2.1-rc.2, no user
    layer): top-level and group rows by id, and the ids that run only inside agent presets (not reachable by a
    patch step on an id)."""
    state, preset = {}, set()
    for e, _, via in rq3.walk(rq3.parse((DATA / "dsh_web_default_config.yml").read_text())):
        if not isinstance(e, dict) or not e.get("id"):
            continue
        if via == "preset":
            preset.add(str(e["id"]))
        else:
            state.setdefault(str(e["id"]), "off" if e.get("disabled") is True else "on")
    return state, preset


DSH_STATE, DSH_PRESET = dsh_state()
DSH_ON = {i for i, v in DSH_STATE.items() if v == "on"}
DSH_MOVED = {i for i, v in DSH_STATE.items() if v == "off"} & DSH_PRESET   # shipped off, run inside the presets
DSH_ROWS = set(layers.ROWS) | set(DSH_CONFIG) | set(DSH_STATE)


# ---------------------------------------------------------------- per-bundle patch steps
def patch_steps(b):
    """inserts: id -> package; override: id -> config; off / on: ids (rows of DSH or of other bundles)."""
    s = {"inserts": {}, "override": {}, "off": set(), "on": set()}
    if b not in SNAP:
        return s
    for op in rq4.ops_of(SNAP[b]["patches"].values()):
        for e, _, via in rq3.walk(op.get("insert") or []):
            if via != "preset" and isinstance(e, dict) and e.get("id"):
                s["inserts"][str(e["id"])] = str(e.get("name", ""))
        if op.get("insert") or not op.get("id"):
            continue
        i = str(op["id"])
        if op.get("disabled") is True or isinstance(op.get("disabled"), rq3.JsExpr):
            s["off"].add(i)
        elif op.get("disabled") is False:
            s["on"].add(i)
        if isinstance(op.get("config"), dict):
            s["override"][i] = op["config"]
    return s


STEPS = {b: patch_steps(b) for b in BY}

# ---------------------------------------------------------------- code: services
CODE = {L["bundle_id"]: L for L in map(json.loads, open(HERE.parent / "RQ1" / "out" / "layers.jsonl"))}
PROVIDES = {b: set(CODE[b]["provides"]) | FACTS[b]["replace"] if b in CODE else set() for b in BY}
INJECT = {b: set(CODE[b]["inject"]) if b in CODE else set() for b in BY}
DSH_PROVIDER_ROWS = C.defaultdict(set)    # service -> DSH rows whose package provides it
for i, r in layers.ROWS.items():
    for s in layers.provided_by_row(i):
        DSH_PROVIDER_ROWS[s].add(i)
DSH_CONSUMERS = {s: [x for x in r["consumers"].split(";") if x] for s, r in layers.SERVICES.items()}

# ---------------------------------------------------------------- registrations: names
NAMES = {x["bundle_id"]: x for x in map(json.loads, open(OUT / "names.jsonl"))} if (OUT / "names.jsonl").exists() else {}
OFF = [json.loads(l) for l in open(DATA / "official_names.jsonl")]
DSH_NAMES = {k: {n for r in OFF for n in r.get(k, [])} for k in ("tools", "commands", "routes", "slots")}
DSH_NAMES["slots"] = {n for n in DSH_NAMES["slots"] if not n.endswith("#")}     # only cells with a literal id
NM = Path.home() / "dsh-sandbox" / "app" / "node_modules" / "@deepseek-ai"
DSH_NAMES["skills"] = {p.parent.name for p in NM.glob("*/*/*/SKILL.md")} | {p.parent.name for p in NM.glob("*/*/SKILL.md")}
SKILLS = C.defaultdict(set)
for r in csv.DictReader(open(ROOT / "experiment-v2" / "RQ2" / "out" / "skills.csv")):
    if r["bundle_id"] in BY and not r["path"].startswith("."):
        SKILLS[r["bundle_id"]].add(r["skill"])


def names(b, kind):
    if kind == "skills":
        return SKILLS.get(b, set()) | set(NAMES.get(b, {}).get("skills", []))
    # routes: only paths passed to webServer.register (RQ1 scan); path constants can name outside APIs
    v = set(CODE.get(b, {}).get(kind, [])) if kind == "routes" else \
        set(NAMES.get(b, {}).get(kind, [])) | set(CODE.get(b, {}).get(kind, []))
    v = {n for n in v if "${" not in n}
    return {n for n in v if not n.endswith("#")} if kind == "slots" else v


# ---------------------------------------------------------------- events: listeners
MODE = {e: r["mode"] for e, r in layers.EVENTS.items()}
CHANGE = {e for e, m in MODE.items() if m in layers.CHANGE_MODES}


def classify(event, takes_next, calls_next, decision, value):
    """'stops' (can end the chain, so the listeners after it and DSH's default are skipped), 'changes' (passes on
    but may return a changed result), or 'passes'."""
    if MODE.get(event) == "waterfall":
        if decision or (takes_next and not calls_next and value):
            return "stops"
        return "changes" if calls_next and value else "passes"
    if MODE.get(event) in ("serial", "bail"):
        return "stops" if decision or value else "passes"
    return "passes"


LISTEN = C.defaultdict(lambda: C.defaultdict(set))   # bundle -> event -> {'stops','changes','passes'}
for b, L in CODE.items():
    if b in BY:
        for ev, takes, calls, dec, val in L.get("handlers", []):
            if ev in CHANGE:
                LISTEN[b][ev].add(classify(ev, takes, calls, dec, val))
DSH_LISTENERS = {e: [x for x in r["listeners"].split(";") if x] for e, r in layers.EVENTS.items()}


# ---------------------------------------------------------------- pair helpers
def pairs_by_key(keyed):
    """keyed: key -> set of bundles. Returns {key: set of cross-repository pairs}."""
    out = {}
    for k, bs in keyed.items():
        ps = {(a, b) for a, b in it.combinations(sorted(bs), 2) if REPO[a] != REPO[b]}
        if ps:
            out[k] = ps
    return out


def involved(pairs):
    return {b for ps in pairs.values() for p in ps for b in p}


def all_pairs(pairs):
    return {p for ps in pairs.values() for p in ps}


# ---------------------------------------------------------------- figure + report shared by the findings
VS_DSH, VS_BUNDLE = "with DSH itself", "with another bundle"


def figure(name, title, types, items, item_title, item_label=str):
    """types: [(label, bundles vs DSH or None, cross-repository pairs dict or None)]
    items: [(item, bundles vs DSH, bundles in pairs)], most involved first."""
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.patches import Patch
    from common import BLUE, INK2, ORANGE, OUT as OUTDIR
    fig, (a, b) = plt.subplots(1, 2, figsize=(13, max(3.4, .3 * max(2 * len(types), len(items)) + 1.4)),
                               gridspec_kw={"width_ratios": [1, 1]})
    h = .38
    for ax, rows, lab, ttl in ((a, [(t, d, involved(p) if p is not None else None) for t, d, p in types],
                                lambda x: x, f"(a) {title}"),
                               (b, items, item_label, f"(b) {item_title}")):
        y = np.arange(len(rows))
        top = max([len(v) if isinstance(v, (set, list)) else (v or 0) for r in rows for v in r[1:]] + [1])
        for yy, (k, d, p) in zip(y, rows):
            for off, v, col in ((-h / 2, d, ORANGE), (h / 2, p, BLUE)):
                n = None if v is None else (len(v) if isinstance(v, (set, list)) else v)
                if n is None:
                    ax.text(top * .01, yy + off, "not applicable", va="center", fontsize=6.8, color=INK2, style="italic")
                    continue
                ax.barh(yy + off, n, height=h * .92, color=col)
                if n:
                        ax.text(n + top * .012, yy + off, f"{n:,}" + (f" ({n / N:.1%})" if ax is a else ""),
                            va="center", fontsize=7, color=INK2)
        ax.set_yticks(y)
        ax.set_yticklabels([lab(r[0]) for r in rows], fontsize=8)
        ax.invert_yaxis()
        ax.set_xlim(0, top * 1.28)
        ax.set_xlabel("bundles")
        ax.grid(axis="y", visible=False)
        ax.set_title(ttl, loc="left")
    fig.legend(handles=[Patch(color=ORANGE, label=f"conflicts {VS_DSH}"), Patch(color=BLUE, label=f"conflicts {VS_BUNDLE}")],
               frameon=False, fontsize=8, loc="upper center", ncol=2)
    fig.tight_layout(rect=(0, 0, 1, .94))
    for ext in ("png", "pdf"):
        fig.savefig(OUTDIR / f"{name}.{ext}", dpi=200)
    plt.close(fig)
    print("wrote", OUTDIR / f"{name}.png")


def type_lines(types):
    L = []
    for t, d, p in types:
        dd = "-" if d is None else f"{len(d):,} ({len(d) / N:.1%})"
        pp = "-" if p is None else f"{len(involved(p)):,} bundles ({len(involved(p)) / N:.1%}), {len(all_pairs(p)):,} pairs"
        L.append(f"  {t}: vs DSH {dd} | vs bundle {pp}")
        if d:
            L.append("      e.g. vs DSH: " + ", ".join(sorted(NAME[b] for b in d)[:6]))
        if p:
            top = sorted(p.items(), key=lambda kv: -len({x for pr in kv[1] for x in pr}))[:6]
            L.append("      most involved: " + "; ".join(f"{k} ({len({x for pr in v for x in pr})})" for k, v in top))
    return L
