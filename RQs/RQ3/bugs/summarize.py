"""Merge the coders' outputs (coding/out_XX.jsonl), check every label against the codebook names, and count the bug
filter and the four dimensions of Zhang et al. (2026). Output: out/summary.txt (counts, every Other and invalid
label, to read), coding/coded.jsonl (all threads merged).
Zhang et al.'s totals (3,864 bugs) are listed next to ours for comparison."""

import collections as C
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
CB = (HERE / "coding" / "CODEBOOK.md").read_text()
sec = lambda a, b: CB[CB.index(a):CB.index(b)]
CAUSES = {}
SYMPT = {}
for part, store in ((sec("### Dimension 2", "Zhang et al. identify"), CAUSES), (sec("### Dimension 3", "### Dimension 4"), SYMPT)):
    cur = None
    for line in part.splitlines():
        m = re.match(r"^(?:- |\d+\. )\*\*(.+?)\*\*", line.strip())
        if m:
            cur = m.group(1); store[cur] = []
        m = re.match(r"^- ([^*`].*?): ", line.strip())
        if m and cur and line.startswith("  "):
            store[cur].append(m.group(1))
TYPES = ["Functional", "Usability & UI", "Compatibility", "Performance", "Security"]
LAYERS = ["User Interface & Interaction", "Prompt Engineering & Context Management", "LLM Reasoning & Planning",
          "Tool / API Orchestration", "Command Execution & Monitoring", "State & Memory Management"]
ZHANG = {"type": {"Functional": 67.0, "Usability & UI": 17.9, "Compatibility": 7.6, "Performance": 5.9, "Security": 1.7},
         "cause": {"API & Integration Errors": 21.4, "Configuration & Setup": 15.9, "User Interaction & UI": 11.1,
                   "Environment & Platform Compatibility": 10.5, "AI Logic & Behavior": 10.0,
                   "Performance & Resource Limits": 8.0, "Command Execution & Parsing": 6.8,
                   "State & Context Management": 6.6, "Code & File Handling": 5.6, "Permissions & Security": 4.1},
         "symptom": {"API & Server Communication": 18.3, "CLI/Terminal Experience": 14.0, "Command Execution": 12.7,
                     "Code & File Operations": 7.3, "AI Model & Output Control": 7.0, "Authentication & Access": 6.7,
                     "User Feedback & Usability": 6.3, "Session & State Management": 5.8, "Configuration & State": 5.4,
                     "Installation & Setup": 4.3, "Security & Data Management": 3.3, "Integration & Compatibility": 3.0,
                     "Model Selection & Availability": 2.5, "Hook & Automation Issues": 1.4, "Cost & Billing": 1.0,
                     "Image & Media Handling": 0.9},
         "layer": {"Tool / API Orchestration": 37.6, "Command Execution & Monitoring": 25.0,
                   "User Interface & Interaction": 16.3, "State & Memory Management": 9.1,
                   "LLM Reasoning & Planning": 6.4, "Prompt Engineering & Context Management": 5.6}}

R = [json.loads(l) for f in sorted((HERE / "coding").glob("out_*.jsonl")) for l in open(f) if l.strip()]
import open_codes as OC  # noqa: E402  (Others -> open-coded categories; new names are added to the valid sets)
for r in R:
    if not r.get("is_bug"):
        continue
    n, rc, sy, lo = r["number"], r["root_cause"], r["symptom"], r["location"]
    if rc["category"] == "Other" and n in OC.CAUSE:
        rc["category"], rc["subcategory"] = OC.CAUSE[n]; rc["new"] = True
    if sy["category"] == "Other" and n in OC.SYMPTOM:
        sy["category"], sy["subcategory"] = OC.SYMPTOM[n]; sy["new"] = True
    if lo["layer"] == "Other" and n in OC.LOCATION:
        lo["layer"] = OC.LOCATION[n]; lo["new"] = True
for c, s in OC.CAUSE.values():
    CAUSES.setdefault(c, []).append(s) if s not in CAUSES.get(c, []) else None
for c, s in OC.SYMPTOM.values():
    SYMPT.setdefault(c, []).append(s) if s not in SYMPT.get(c, []) else None
LAYERS = LAYERS + sorted(set(OC.LOCATION.values()))
inp = {json.loads(l)["number"] for f in (HERE / "coding").glob("in_*.jsonl") for l in open(f)}
with open(HERE / "coding" / "coded.jsonl", "w") as f:
    for r in sorted(R, key=lambda r: r["number"]):
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
T = {json.loads(l)["number"]: json.loads(l) for l in open(HERE / "coding" / "threads.jsonl")}
tag = re.compile(r"^\s*[\[【(（]\s*(bug|bugs|bug report|bug反馈|bug 报告|缺陷|问题|报错)\s*[\]】)）]|^\s*bug\s*[:：]", re.I)
B = [r for r in R if r.get("is_bug")]
L = []
w = L.append
w(f"coded {len(R)} / input {len(inp)} | missing {sorted(inp - {r['number'] for r in R})[:20]}")
w(f"4 bugs: {len(B)} ({len(B) / len(R):.1%}) | excluded {len(R) - len(B)}: " +
  ", ".join(f"{k} {v}" for k, v in C.Counter(r.get("exclusion") for r in R if not r.get("is_bug")).most_common()))
w(f"  bugs by category: " + ", ".join(f"{k} {v}" for k, v in C.Counter(T[r['number']]['category']['name'] for r in B).most_common()) +
  f" | [bug]-tagged title: {sum(1 for r in B if tag.search(T[r['number']]['title']))}")
pct = lambda n: f"{n:4d} {n / len(B):6.1%}"
bad = []


def table(name, key, valid, zh):
    w(f"\n=== {name}  (ours | Zhang et al.)")
    c = C.Counter(key(r) for r in B)
    for k, n in c.most_common():
        if k not in valid and k not in ("Other", "Unknown"):
            bad.append((name, k))
        w(f"  {pct(n)} | {zh.get(k, '-'):>5}  {k}")


table("BUG TYPE", lambda r: r.get("bug_type"), TYPES, ZHANG["type"])
table("ROOT CAUSE", lambda r: r["root_cause"]["category"], CAUSES, ZHANG["cause"])
sub = C.Counter((r["root_cause"]["category"], r["root_cause"].get("subcategory")) for r in B)
for (cat, s), n in sorted(sub.items(), key=lambda x: (-x[1])):
    if cat in CAUSES and s not in CAUSES[cat]:
        bad.append(("cause sub", f"{cat} / {s}"))
w("  subcategories: " + "; ".join(f"{c}/{s} {n}" for (c, s), n in sub.most_common(25)))
table("SYMPTOM", lambda r: r["symptom"]["category"], SYMPT, ZHANG["symptom"])
sub = C.Counter((r["symptom"]["category"], r["symptom"].get("subcategory")) for r in B)
for (cat, s), n in sub.items():
    if cat in SYMPT and s not in SYMPT[cat]:
        bad.append(("symptom sub", f"{cat} / {s}"))
w("  subcategories: " + "; ".join(f"{c}/{s} {n}" for (c, s), n in sub.most_common(25)))
table("LOCATION", lambda r: r["location"]["layer"], LAYERS, ZHANG["layer"])
w("\n=== COMPONENT: " + ", ".join(f"{k} {v}" for k, v in C.Counter(r.get("component") for r in B).most_common()))
w("=== RESOLVED BY: " + ", ".join(f"{k} {v}" for k, v in C.Counter(r.get("resolved_by") for r in B).most_common()))
w("=== CONFIDENCE: " + ", ".join(f"{k} {v}" for k, v in C.Counter(r.get("confidence") for r in R).most_common()))
w("\n=== OTHER (to open-code)")
for dim, k in (("cause", "root_cause"), ("symptom", "symptom"), ("location", "location")):
    for r in B:
        d = r[k]
        if (d.get("category") or d.get("layer")) == "Other":
            w(f"  [{dim}] #{r['number']}: {d.get('other')}")
w("\n=== INVALID LABELS: " + ("; ".join(f"{a}: {b}" for a, b in bad) or "none"))
(HERE / "out" / "summary.txt").write_text("\n".join(L) + "\n")
print("\n".join(L))
