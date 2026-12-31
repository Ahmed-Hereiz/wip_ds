"""Shared loader for the RQ1 layer findings: what each bundle does in each layer of the harness.

Inputs
  data/official_*.csv      what DSH offers at the end of collection (official_catalog.py, official_classes.py)
  out/layers.jsonl         what each bundle's code does (scan_layers.py, sail)
  bundle patches           experiment/RQ3 snapshot, parsed with the v1 patch parser (rq3.parse via rq4.ops_of)
Population: common.population() (repos > 10 stars, one record per name).

Per bundle, `facts()` returns a dict of sets:
  config    own_rows (inserts a row of its own), override (changes the config of a row DSH ships),
            off (turns off a row DSH ships), on (turns on a row DSH ships off), provider_off (services whose
            provider row it turns off)
  services  use (official services in inject or ctx.<x>), provide_new (names DSH does not have),
            replace (official names it provides, by name or by extending an official service class imported from
            an @deepseek-ai package: data/official_service_classes.csv)
  registers official_service.method calls that add to an official service
  events    listen (official events it subscribes to), listen_change (those dispatched as waterfall / serial /
            bail, where a listener can change or stop the result), emit_own (events of its own),
            stops (of those, events where one of its listeners can stop the listeners after it: a waterfall
            listener that skips next() or returns a stop decision; a serial / bail listener that returns a stop decision)
  for the collisions draft    needs (DSH services in inject), provides_all (every service name it provides), settings (row ->
            config), tools / routes / slots (names it registers), repo
"""

import collections as C
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(ROOT / "experiment" / "RQ4"))
from common import population  # noqa: E402
import rq4  # noqa: E402
from rq4 import rq3  # noqa: E402

DATA = HERE / "data"
rd = lambda n: list(csv.DictReader(open(DATA / n)))
SERVICES = {r["service"]: r for r in rd("official_services.csv")}
EVENTS = {r["event"]: r for r in rd("official_events.csv")}
ROWS = {r["id"]: r for r in rd("official_rows.csv")}
CHANGE_MODES = {"waterfall", "serial", "bail"}

pkg = lambda name: "@deepseek-ai/dsh-" + name
# official service classes (official_classes.py): class name -> service; `default` aliases left out (ambiguous)
SERVICE_CLASS = {r["class"]: r["service"] for r in rd("official_service_classes.csv") if r["class"] != "default"}
PROVIDES = C.defaultdict(set)             # npm package -> services its classes provide (the service class map)
for r in rd("official_service_classes.csv"):
    if r["service"] in SERVICES:
        PROVIDES[r["package"]].add(r["service"])
provided_by_row = lambda i: PROVIDES.get("/".join(ROWS[i]["package"].split("/")[:2]), set())


def _norm(v):
    """Config with string keys, so two configs can be compared as sorted JSON."""
    if isinstance(v, dict):
        return {str(k): _norm(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v


def config_facts(patches):
    f = {k: set() for k in ("own_rows", "official_rows", "override", "off", "on", "provider_off")}
    f["settings"] = {}                     # official row id -> the config this bundle's patch leaves on it (last step)
    f["provides_rows"] = set()             # DSH services its patch provides by inserting DSH's own provider packages
    for op in rq4.ops_of(patches):
        for e, _, via in rq3.walk(op.get("insert") or []):
            if via == "preset" or not isinstance(e, dict):
                continue
            name = str(e.get("name", ""))
            (f["official_rows"] if name.startswith("@deepseek-ai/") else f["own_rows"]).add(str(e.get("id") or name))
            if name.startswith("@deepseek-ai/") and e.get("disabled") is not True:
                f["provides_rows"] |= PROVIDES.get("/".join(name.split("/")[:2]), set())
        if op.get("insert") or not op.get("id"):
            continue
        i = str(op["id"])
        if i not in ROWS:
            continue
        if op.get("disabled") is True or isinstance(op.get("disabled"), rq3.JsExpr):
            f["off"].add(i)
            f["provider_off"] |= provided_by_row(i)
        elif op.get("disabled") is False and ROWS[i]["disabled"] == "True":
            f["on"].add(i)
        if "config" in op:
            f["override"].add(i)
            f["settings"][i] = json.dumps(_norm(op["config"]), sort_keys=True, default=str)
    return f


def code_facts(L):
    use = (set(L["inject"]) | set(L["ctx_keys"])) & set(SERVICES)
    replace = set(L["provides"]) & set(SERVICES)
    via_class = set()
    for cls, parent, package in L["extends"]:
        name = parent.split(".")[-1]
        if package.startswith("@deepseek-ai/") and SERVICE_CLASS.get(name) in SERVICES:
            via_class.add(SERVICE_CLASS[name])
    reg = {r for r in L["registers"] if r.split(".")[0] in SERVICES}
    listen = set(L["listens"]) & set(EVENTS)
    stops = set()   # change-capable DSH events where a listener of this bundle can stop the listeners after it
    for ev, takes_next, calls_next, decision, value in L.get("handlers", []):
        if ev not in EVENTS or EVENTS[ev]["mode"] not in CHANGE_MODES:
            continue
        if EVENTS[ev]["mode"] == "waterfall" and takes_next and (not calls_next or decision):
            stops.add(ev)
        elif EVENTS[ev]["mode"] in ("serial", "bail") and decision:
            stops.add(ev)
    return {"use": use, "provide_new": set(L["provides"]) - set(SERVICES), "replace": replace | via_class,
            "replace_by_name": replace, "replace_by_class": via_class, "registers": reg, "listen": listen,
            "listen_change": {e for e in listen if EVENTS[e]["mode"] in CHANGE_MODES},
            "emit_own": set(L["emits"]) - set(EVENTS), "needs": set(L["inject"]) & set(SERVICES),
            "provides_all": set(L["provides"]) | via_class, "stops": stops, "tools": set(L.get("tools", [])),
            "routes": set(L.get("routes", [])), "slots": set(L.get("slots", []))}


def facts():
    P = population()
    by = {r["bundle_id"]: r for r in P.values()}
    S = rq3.snapshot()
    code = {L["bundle_id"]: L for L in map(json.loads, open(HERE / "out" / "layers.jsonl"))}
    out = {}
    for b, r in by.items():
        x = {"name": r["name"], "stars": int(r["repo_stars"] or 0), "has_code": b in code and code[b]["files"] > 0}
        x.update(config_facts(S[b]["patches"].values()) if b in S else config_facts([]))
        x.update(code_facts(code[b]) if b in code else code_facts(
            {"inject": [], "ctx_keys": [], "provides": [], "extends": [], "registers": [], "listens": [], "emits": []}))
        x["repo"] = r["repo"]
        out[b] = x
    return out
