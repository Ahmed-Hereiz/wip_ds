"""What bundles expect from DSH that DSH no longer has (or never had), at the end of our collection.

A bundle depends on parts of DSH that npm cannot version: the row ids its patch changes, the config keys it sets on
DSH's rows, the services it declares in `inject`, and the events it listens to. When DSH renames or removes one of
them, nothing warns the bundle. For each kind we compare what the bundle uses with what DSH offers at the last commit
before the end of collection (d02ea37, 0.2.1-rc.3), and with what DSH offered at any of its earlier releases
(git tags on or before END), to tell "DSH removed or renamed it" from "DSH never had it".

  row ids       ids that a bundle's patch changes, turns on or off (not ones it inserts itself)
                DSH: rows inserted by packages/bundle/{base,web-app}/cordis.patch.yml (+ web-app's preset patches)
                never in DSH: split into "inserted by another bundle" and "nowhere"
                what happens: the step names an unknown id, so DSH prints a warning and skips it (app-boot README)
  config keys   top-level keys a bundle sets on a row that runs a DSH package (a changed DSH row, or its own row
                that loads a DSH package)
                DSH: every key declared in the package's block of docs/config-catalog.md (all pasted types, so a
                key is flagged only if DSH declares it nowhere for that package)
                what happens: schemastery accepts unknown keys silently, and since a patch replaces the whole config,
                DSH's own settings of that row are lost as well (the `persona` -> `personaPrefix` case)
  services      `inject` names that DSH had at some release but not at the end (RQ1 lifetime, host + web UI), that no
                bundle provides
                what happens: the plugin waits for the service and never starts, without an error
  events        DSH-style event names (with a '/') a bundle listens to
                DSH: docs/event-producer-consumer.md; names a bundle emits itself are left out
                what happens: the listener is never called
Output: out/f9_dsh_mismatch.txt, out/f9_dsh_mismatch.csv (one row per bundle and item), out/f9_dsh_mismatch.{png,pdf}
"""
import collections as C
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

import conflicts as K
import layers

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
DSH = Path.home() / "dsh-src" / "deepseek-harness-full"
FINAL = "d02ea370ee15556a643207eeb21810c29ca8c437"
N = len(K.BY)


def git(*a):
    return subprocess.run(["git", "-C", str(DSH), *a], capture_output=True, text=True, errors="replace").stdout


tags = [l.split() for l in git("for-each-ref", "--sort=creatordate", "--format=%(refname:short) %(creatordate:short)",
                               "refs/tags").splitlines()]
RELEASES = [(t, d) for t, d in tags if d <= "2026-10-22"] + [(FINAL[:7], "2026-10-22")]


# ---------------------------------------------------------------- DSH at each release
def rows_at(ref):
    ids = {}
    for f in ("base", "web-app"):
        text = git("show", f"{ref}:packages/bundle/{f}/cordis.patch.yml")
        for op in K.rq3.parse(text) or []:
            if isinstance(op, dict):
                for e, _, via in K.rq3.walk(op.get("insert") or []):
                    if isinstance(e, dict) and e.get("id"):
                        ids.setdefault(str(e["id"]), str(e.get("name", "")))
    return ids


HEAD = re.compile(r"^## `(@[^`]+)`\s*$", re.M)
KEYLINE = re.compile(r"^\s+(?:readonly\s+)?['\"]?([A-Za-z_$][\w$]*)['\"]?\??\s*:", re.M)


def config_keys_at(ref):
    """package -> every key declared in its section (both catalog layouts: with and without BEGIN/END markers)."""
    text = git("show", f"{ref}:docs/config-catalog.md")
    heads = list(HEAD.finditer(text))
    out = {}
    for h, nxt in zip(heads, heads[1:] + [None]):
        body = text[h.end(): nxt.start() if nxt else len(text)]
        code = "\n".join(re.findall(r"```ts[^\n]*\n(.*?)```", body, re.S))
        code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
        out[h.group(1)] = set(KEYLINE.findall(code))
    return out


EVROW = re.compile(r"^\| `([^`]+)` \| `(\w+)` \|", re.M)


def events_at(ref):
    return {e for e, _ in EVROW.findall(git("show", f"{ref}:docs/event-producer-consumer.md"))}


HIST = {}
for t, d in RELEASES:
    HIST[t] = {"date": d, "rows": rows_at(t), "keys": config_keys_at(t), "events": events_at(t)}
END_T = RELEASES[-1][0]
END = HIST[END_T]
END_ROWS = set(END["rows"]) | K.DSH_ROWS
END_KEYS, END_EVENTS = END["keys"], END["events"]


def last_seen(kind, test):
    """the last release where DSH still had it (None if never)."""
    seen = [t for t, _ in RELEASES if test(HIST[t][kind])]
    return seen[-1] if seen else None


def removed_after(t):
    """date of the first release after t (when it was gone)."""
    i = [x for x, _ in RELEASES].index(t)
    return RELEASES[i + 1][1] if i + 1 < len(RELEASES) else ""


# ---------------------------------------------------------------- bundles
ALL_INSERTS = C.defaultdict(set)              # row id -> bundles inserting it
for b, s in K.STEPS.items():
    for i in s["inserts"]:
        ALL_INSERTS[i].add(b)


def pkg_of_row(i):
    if i in layers.ROWS:
        return layers.ROWS[i]["package"]
    return END["rows"].get(i, "")


def config_sets(b):
    """(row id, DSH package, keys) for every config a bundle sets on a row that runs a DSH package."""
    out = []
    if b not in K.SNAP:
        return out
    for op in K.rq4.ops_of(K.SNAP[b]["patches"].values()):
        for e, _, via in K.rq3.walk(op.get("insert") or []):
            if isinstance(e, dict) and str(e.get("name", "")).startswith("@deepseek-ai/") and isinstance(e.get("config"), dict):
                out.append((str(e.get("id", "")), str(e["name"]), set(map(str, e["config"])), "own row or preset"))
        if not op.get("insert") and op.get("id") and isinstance(op.get("config"), dict):
            i = str(op["id"])
            mine = K.STEPS[b]["inserts"].get(i, "")
            pkg = mine if mine.startswith("@deepseek-ai/") else ("" if mine else pkg_of_row(i))
            if pkg:
                out.append((i, pkg, set(map(str, op["config"])), "own row or preset" if mine else "DSH's row"))
    return out


def catalog_pkg(pkg, keys_by_pkg):
    if pkg in keys_by_pkg:
        return pkg
    base = "/".join(pkg.split("/")[:2])
    return base if base in keys_by_pkg else None


EMITTED = {e for L in K.CODE.values() for e in L["emits"]}
LIFE = {r["service"]: r for r in csv.DictReader(open(HERE.parent / "RQ1" / "data" / "official_services_lifetime.csv"))}
END_SVCS = {x for x, r in LIFE.items() if r["current"] == "True"} | set(layers.SERVICES)
PROVIDED = {s for v in K.PROVIDES.values() for s in v}

rec = []          # bundle, kind, item, status, last_dsh_release, gone_since
for b in K.BY:
    s = K.STEPS[b]
    # row ids
    for i in sorted((set(s["override"]) | s["off"] | s["on"]) - set(s["inserts"])):
        if i in END_ROWS:
            continue
        ls = last_seen("rows", lambda r: i in r)
        if ls:
            rec.append((b, "row id", i, "DSH removed or renamed", ls, removed_after(ls)))
        elif ALL_INSERTS[i] - {b}:
            rec.append((b, "row id", i, "another bundle's row", "", ""))
        else:
            rec.append((b, "row id", i, "never in DSH", "", ""))
    # config keys
    for i, pkg, keys, where in config_sets(b):
        cp = catalog_pkg(pkg, END_KEYS)
        if cp is None or not END_KEYS[cp]:
            continue
        for k in sorted(keys - END_KEYS[cp]):
            ls = last_seen("keys", lambda kk: k in kk.get(catalog_pkg(pkg, kk) or "", set()))
            rec.append((b, "config key", f"{pkg.replace('@deepseek-ai/dsh-', '')}: {k}", "DSH removed or renamed" if ls
                        else "never in DSH", ls or "", removed_after(ls) if ls else "", where))
    # services (same rule as RQ1 services_undeclared.py: injected, or read without inject, and not provided by
    # the bundle itself)
    reads = set(K.CODE.get(b, {}).get("ctx_keys", []))
    for sv in sorted((K.INJECT[b] | reads) - K.PROVIDES[b]):
        if sv in LIFE and sv not in END_SVCS:
            rec.append((b, "service", sv, "DSH removed or renamed", LIFE[sv]["last"],
                        next((d for _, d in RELEASES if d > LIFE[sv]["last"]), "")))
    # events
    if b in K.CODE:
        for e in sorted(set(K.CODE[b]["listens"])):
            if "/" not in e or e in END_EVENTS or e in EMITTED or e.startswith("internal/"):
                continue
            ls = last_seen("events", lambda ev: e in ev)
            if ls:
                rec.append((b, "event", e, "DSH removed or renamed", ls, removed_after(ls)))

rec = sorted({r if len(r) == 7 else r + ("",) for r in rec})
with open(OUT / "f9_dsh_mismatch.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["bundle_id", "kind", "item", "status", "last_dsh_release_with_it", "gone_since", "where"])
    w.writerows(rec)

# ---------------------------------------------------------------- report
L = [f"DSH releases compared: {len(RELEASES)} ({RELEASES[0][0]} .. {END_T}) | bundles {N:,}",
     f"DSH at end: rows {len(END_ROWS)}, packages with config keys {sum(1 for v in END_KEYS.values() if v)}, "
     f"events {len(END_EVENTS)}, services {len(END_SVCS)}", ""]
KINDS = ["row id", "config key", "service", "event"]
gone = C.defaultdict(set); never = C.defaultdict(set)
for b, k, it, st, ls, gs, wh in rec:
    (gone if st == "DSH removed or renamed" else never)[k].add(b)
anyg = set().union(*gone.values()) if gone else set()
L.append(f"bundles using something DSH removed or renamed: {len(anyg)} ({len(anyg) / N:.1%})")
for k in KINDS:
    items = C.Counter(it for b, kk, it, st, *_ in rec if kk == k and st == "DSH removed or renamed")
    L.append(f"  {k:11s} {len(gone[k]):4d} bundles ({len(gone[k]) / N:.1%}) | items {len(items)} | top: "
             + ", ".join(f"{x} {n}" for x, n in items.most_common(8)))
L.append("")
L.append("not removed, but never in DSH:")
for k in ("row id", "config key"):
    by = C.Counter(st for b, kk, it, st, *_ in rec if kk == k and st != "DSH removed or renamed")
    bs = {b for b, kk, it, st, *_ in rec if kk == k and st != "DSH removed or renamed"}
    items = C.Counter(it for b, kk, it, st, *_ in rec if kk == k and st != "DSH removed or renamed")
    L.append(f"  {k:11s} {len(bs):4d} bundles | {dict(by)} | top: " + ", ".join(f"{x} {n}" for x, n in items.most_common(10)))
L.append("")
L.append("when DSH removed what bundles still use (first release without it):")
for k in KINDS:
    when = C.Counter(gs for b, kk, it, st, ls, gs, wh in rec if kk == k and st == "DSH removed or renamed")
    L.append(f"  {k:11s} " + ", ".join(f"{d} {n}" for d, n in sorted(when.items())))
(OUT / "f9_dsh_mismatch.txt").write_text("\n".join(L) + "\n")
print("\n".join(L))

cw = C.Counter(wh for b, k, it, st, ls, gs, wh in rec if k == "config key" and st == "DSH removed or renamed")
cwb = {w: len({b for b, k, it, st, ls, gs, wh in rec if k == "config key" and st == "DSH removed or renamed" and wh == w}) for w in cw}
extra = [f"config keys DSH removed, where they are set (bundles): {cwb}"]
(OUT / "f9_dsh_mismatch.txt").write_text((OUT / "f9_dsh_mismatch.txt").read_text() + "\n".join(extra) + "\n")
print("\n".join(extra))

# ---------------------------------------------------------------- figure: what DSH removed, when, and who still uses it
import datetime as dt
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

BLUE, ORANGE, SKY, GREEN, VERM, PURPLE, GREY = "#0072B2", "#E69F00", "#56B4E9", "#009E73", "#D55E00", "#CC79A7", "#BBBBBB"
INK, MUTED = "#222222", "#666666"
WHAT = {"row id": ("Patch step on a row", "skipped with a warning", SKY),
        "config key": ("Config key", "ignored silently", ORANGE),
        "service": ("Service", "plugin never starts", VERM),
        "event": ("Event", "listener never called", PURPLE)}
items = C.defaultdict(set); gone_at = {}
for b, k, it, st, ls, gs, wh in rec:
    if st == "DSH removed or renamed":
        items[(k, it)].add(b); gone_at[(k, it)] = gs
plt.rcParams.update({"font.size": 8, "axes.edgecolor": MUTED, "xtick.color": MUTED, "ytick.color": INK})
keys = []
for k in KINDS:
    ks = sorted([x for x in items if x[0] == k], key=lambda x: -len(items[x]))
    keys += [x for x in ks if len(items[x]) >= 2][:6]
keys = keys[::-1]
fig, ax = plt.subplots(figsize=(7.2, 0.24 * len(keys) + 0.9))
for y, key in enumerate(keys):
    d = dt.date.fromisoformat(gone_at[key]); n = len(items[key])
    ax.scatter([d], [y], s=18 + n * 5, color=WHAT[key[0]][2], edgecolor="white", linewidth=0.8, zorder=3)
    ax.text(d + dt.timedelta(days=2.2 + n * 0.05), y, str(n), va="center", fontsize=7, color=INK)
ax.set_yticks(range(len(keys)), [it for _, it in keys], fontfamily="monospace", fontsize=7)
ax.set_xlim(dt.date(2026, 8, 13), dt.date(2026, 10, 26))
ax.axvline(dt.date(2026, 9, 28), color=GREY, linestyle="--", linewidth=0.8, zorder=1)
ax.text(dt.date(2026, 9, 28), len(keys) - 0.4, " DSH 0.2", fontsize=7, color=MUTED, va="bottom")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d")); ax.xaxis.set_major_locator(mdates.WeekdayLocator(interval=2))
ax.set_xlabel("first DSH release without it (bubble: bundles still using it at the end of our collection)", color=MUTED)
ax.spines[["top", "right"]].set_visible(False); ax.tick_params(axis="y", length=0)
ax.xaxis.grid(True, color="#E5E5E5", linewidth=0.6); ax.set_axisbelow(True); ax.set_ylim(-0.7, len(keys) - 0.1)
ax.legend(handles=[plt.Line2D([], [], marker="o", linestyle="", color=c, markersize=6) for _, (t, w, c) in WHAT.items()],
          labels=[f"{t}: {w}" for _, (t, w, c) in WHAT.items()], fontsize=7, frameon=False, loc="upper left",
          bbox_to_anchor=(-0.02, -0.16), ncol=2)
for ext in ("png", "pdf"):
    fig.savefig(OUT / f"f9_dsh_mismatch.{ext}", dpi=220, bbox_inches="tight")
