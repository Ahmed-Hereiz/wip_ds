"""Merge the coders' labels of the plugin-issue sample (coding/out_XX.jsonl), apply the open codes (open_codes.py),
check every label against the taxonomy, and count each dimension next to the DSH Discussions bugs and Zhang et al.
Output: coding/coded.jsonl, out/summary.txt."""

import collections as C
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
BUGS = HERE.parent / "bugs"
sys.path.insert(0, str(BUGS))
src = (BUGS / "summarize.py").read_text().split("T = {json.loads")[0].replace('HERE = Path(__file__).parent', f'HERE = Path("{BUGS}")')
exec(src)                                   # CAUSES, SYMPT (incl. Discussions open codes), LAYERS, ZHANG, R = Discussions
DB = [r for r in R if r.get("is_bug")]
HERE = Path(__file__).parent              # the exec above rebinds HERE to bugs/
sys.path.insert(0, str(HERE))
try:
    import open_codes_issues as OI          # noqa: E402,F811
except ImportError:
    OI = None
I = [json.loads(l) for f in sorted((HERE / "coding").glob("out_*.jsonl")) for l in open(f) if l.strip()]
inp = {json.loads(l)["id"] for f in (HERE / "coding").glob("in_*.jsonl") for l in open(f)}
for r in I:
    if OI and r["id"] in OI.EXCLUDE:
        r.update(is_bug=False, exclusion=OI.EXCLUDE[r["id"]], note=(r.get("note") or "") + " [recoded when merging]")
    if not r.get("is_bug") or not OI:
        continue
    for dim, table, k in (("root_cause", OI.CAUSE, "category"), ("symptom", OI.SYMPTOM, "category"), ("location", OI.LOCATION, "layer")):
        d = r[dim]
        if d.get(k) == "Other" and r["id"] in table:
            v = table[r["id"]]
            if k == "layer":
                d["layer"] = v
            else:
                d["category"], d["subcategory"] = v
            d["new_in_issues"] = True
if OI:
    for c, s in list(OI.CAUSE.values()):
        CAUSES.setdefault(c, []).append(s) if s not in CAUSES.get(c, []) else None
    for c, s in list(OI.SYMPTOM.values()):
        SYMPT.setdefault(c, []).append(s) if s not in SYMPT.get(c, []) else None
    LAYERS = LAYERS + sorted(set(OI.LOCATION.values()) - set(LAYERS))
with open(HERE / "coding" / "coded.jsonl", "w") as f:
    for r in sorted(I, key=lambda r: r["id"]):
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
B = [r for r in I if r.get("is_bug")]
L, bad = [], []
w = L.append
w(f"coded {len(I)} / sample {len(inp)} | missing {sorted(inp - {r['id'] for r in I})[:10]}")
w(f"bugs: {len(B)} ({len(B) / len(I):.1%}) | excluded {len(I) - len(B)}: " +
  ", ".join(f"{k} {v}" for k, v in C.Counter(r.get('exclusion') for r in I if not r.get('is_bug')).most_common()))
repo = lambda r: r["id"].split("#")[0]
w("by repo (bugs / sampled): " + ", ".join(f"{k.split('/')[1]} {sum(1 for r in B if repo(r) == k)}/{v}"
                                          for k, v in C.Counter(repo(r) for r in I).most_common()))


def table(name, key, valid, zh, sub=None):
    ci, cd = C.Counter(key(r) for r in B), C.Counter(key(r) for r in DB)
    w(f"\n=== {name}   plugin issues | DSH discussions | Zhang")
    for k in sorted(set(ci) | set(cd), key=lambda k: -ci[k]):
        if k in ci and k not in valid and k not in ("Other", "Unknown"):
            bad.append((name, k))
        w(f"  {ci[k]:4d} {ci[k] / len(B):6.1%} | {cd[k] / len(DB):6.1%} | {zh.get(k, '-'):>5}  {k}")
    if sub:
        s = C.Counter((r[sub]["category"], r[sub].get("subcategory")) for r in B)
        for (c, x), n in s.items():
            if c in valid and x not in valid[c]:
                bad.append((name + " sub", f"{c} / {x}"))
        w("  subcategories: " + "; ".join(f"{c}/{x} {n}" for (c, x), n in s.most_common(20)))


table("BUG TYPE", lambda r: r.get("bug_type"), ZHANG["type"], ZHANG["type"])
table("ROOT CAUSE", lambda r: r["root_cause"]["category"], CAUSES, ZHANG["cause"], "root_cause")
table("SYMPTOM", lambda r: r["symptom"]["category"], SYMPT, ZHANG["symptom"], "symptom")
table("LOCATION", lambda r: r["location"]["layer"], LAYERS, ZHANG["layer"])
w("\n=== FAULT ORIGIN: " + ", ".join(f"{k} {v} ({v / len(B):.0%})" for k, v in C.Counter(r.get('fault_origin') for r in B).most_common()))
w("=== RESOLVED BY: " + ", ".join(f"{k} {v} ({v / len(B):.0%})" for k, v in C.Counter(r.get('resolved_by') for r in B).most_common()))
w("=== CONFIDENCE: " + ", ".join(f"{k} {v}" for k, v in C.Counter(r.get('confidence') for r in I).most_common()))
w("\n=== OTHER (to open-code)")
for dim, k in (("cause", "root_cause"), ("symptom", "symptom"), ("location", "location")):
    for r in B:
        d = r[k]
        if (d.get("category") or d.get("layer")) == "Other":
            w(f"  [{dim}] {r['id']}: {d.get('other')}")
w("\n=== INVALID LABELS: " + ("; ".join(f"{a}: {b}" for a, b in bad) or "none"))
(HERE / "out" / "summary.txt").write_text("\n".join(L) + "\n")
print("\n".join(L))
