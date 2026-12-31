"""RQ3 tables in the format of Zhang et al. (2026), Tables 2, 3, 5, 7: category / subcategory, description, count
and share of the 265 bugs, and Zhang et al.'s share (of 3,864 bugs in Claude Code, Codex, Gemini CLI) next to it.
Descriptions are Zhang et al.'s (coding/CODEBOOK.md); new categories (open coding, open_codes.py) are marked †.
Output: out/bug_types.tex, out/root_causes.tex, out/symptoms.tex, out/locations.tex."""

import collections as C
import re
from pathlib import Path

HERE = Path(__file__).parent
exec((HERE / "summarize.py").read_text().split("T = {json.loads")[0])  # R (open codes applied), CAUSES, SYMPT, ZHANG
B = [r for r in R if r.get("is_bug")]
N = len(B)
CB = (HERE / "coding" / "CODEBOOK.md").read_text()
DESC = {m[0]: m[1] for m in re.findall(r"^\s*(?:- |\d+\. )\*{0,2}`?([^*`:]+?)`?\*{0,2}: (.+)$", CB, re.M)}
DESC = {k: v[0].upper() + v[1:] for k, v in DESC.items()}
# Category-level descriptions as worded in Zhang et al.'s Tables 3 and 5 and Sec. 2.1 / 4.1
DESC.update({
    "Functional": "A feature does not work as expected, failing to execute or returning wrong results.",
    "Usability & UI": "The interface introduces friction, ambiguity, or misleading feedback.",
    "Compatibility": "The harness works in one environment but fails in another, such as an OS, runtime, or provider.",
    "Performance": "Latency, throughput, or resource use degrades, even if the results are correct.",
    "Security": "Unsafe behavior enables unauthorized access, data exposure, or destructive actions.",
    "API & Integration Errors": "Failures occur at integration boundaries with external APIs or services.",
    "Configuration & Setup": "Failures caused by incorrect, incomplete, or inconsistent system configuration.",
    "User Interaction & UI": "Failures arising from incorrect assumptions about user interaction or interface behavior.",
    "Environment & Platform Compatibility": "Failures due to mismatches between system assumptions and execution environments.",
    "AI Logic & Behavior": "Failures intrinsic to model reasoning or behavioral constraints.",
    "Performance & Resource Limits": "Failures caused by exceeding practical runtime or resource constraints.",
    "Command Execution & Parsing": "Failures during command construction, parsing, or execution.",
    "State & Context Management": "Failures related to incorrect handling of session state or conversational context.",
    "Code & File Handling": "Failures caused by incorrect processing or manipulation of code and files.",
    "Permissions & Security": "Failures related to improper enforcement or use of security mechanisms.",
    "API & Server Communication": "Remote requests fail or return unexpected server-side errors.",
    "CLI/Terminal Experience": "Interaction with the interface behaves unexpectedly, making input, output, or navigation unreliable.",
    "Command Execution": "Commands executed on behalf of users do not run to completion or behave incorrectly.",
    "Code & File Operations": "Editing project files produces missing, misplaced, or inconsistent changes.",
    "AI Model & Output Control": "Model issues that confuse users or derail task completion.",
    "Authentication & Access": "Login, credential, or permission flows fail.",
    "User Feedback & Usability": "System messages and guidance are unclear or misleading.",
    "Session & State Management": "Sessions fail to persist, resume, or keep a consistent state.",
    "Configuration & State": "Configurations are applied inconsistently, causing repeated failures.",
    "Installation & Setup": "Setup steps fail, blocking initial use or correct operation.",
    "Security & Data Management": "Security handling is flawed, risking exposure or unauthorized actions.",
    "Integration & Compatibility": "Interactions with external tools break due to integration-specific constraints.",
    "Model Selection & Availability": "Model selection or access fails.",
    "Hook & Automation Issues": "Automation triggers run at the wrong time or fail in the expected context.",
    "Cost & Billing": "Billing or usage accounting is wrong.",
    "Image & Media Handling": "Media upload, processing, or rendering fails.",
    "User Interface & Interaction": "Captures user commands and displays results, here the web, desktop, and terminal interfaces.",
    "Prompt Engineering & Context Management": "Builds the prompts from the request, files, and tool metadata, and compresses the context.",
    "LLM Reasoning & Planning": "Calls the model backends, streams and parses their output, and plans the steps of a task.",
    "Tool / API Orchestration": "Defines the tool schemas, validates the tool calls of the model, and routes them to tools.",
    "Command Execution & Monitoring": "Provides the runtime where commands run, including runtimes, build systems, and dependency managers.",
    "State & Memory Management": "Keeps the state of conversations and tasks, their memory, and their persistence.",
})
DESC.update({
    "Plugin & Extension Errors": "Failures caused by a plugin, or by how plugins are combined with the harness.",
    "Plugin-Core Version Skew": "A plugin is built against an older release of the harness API.",
    "Plugin Composition Conflict": "Two plugins claim the same entry or one overrides the other.",
    "Defective Plugin Code": "The code of a third-party plugin is broken.",
    "Implementation Logic Errors": "Failures caused by a programming error in the logic of the harness.",
    "Native Interop Error": "A native call is made with invalid arguments.",
    "Control-Flow Error": "The code takes a wrong branch or relies on a wrong assumption.",
    "Incomplete Feature Wiring": "A feature is implemented but not connected to the interface.",
    "Data Transformation Error": "Data is converted or aggregated incorrectly.",
    "Stale State Snapshot": "A value captured earlier is used instead of the current one.",
    "Browser Incompatibility": "The web interface uses browser features that older browsers lack.",
    "Resource Leak / Accumulation": "Resources are not released and accumulate over time.",
    "Inefficient Processing": "Work is repeated or done in a costly way.",
    "Sandbox Boundary Not Enforced": "A workspace boundary can be bypassed.",
    "Performance Degradation": "The harness becomes slow or uses excessive resources without failing.",
    "Excessive Memory Use": "Memory use grows without bound.",
    "Slow Response": "Responses or the interface become slow.",
    "Context Compaction Failure": "Compaction does not run or loops.",
    "Plugin System": "Loads, mounts, and composes the plugins of a profile when the harness starts.",
    "Packaging & Distribution": "Builds, publishes, installs, and updates the harness and its desktop app.",
    "Unknown": "The thread gives no evidence of the cause.",
})
NEW = {x for v in list(OC.CAUSE.values()) + list(OC.SYMPTOM.values()) for x in v} | set(OC.LOCATION.values())
NEW -= set(ZHANG["cause"]) | set(ZHANG["symptom"])  # existing categories that got a new subcategory
# Zhang et al.'s subcategory shares, from their Tables 3 and 5
P = (HERE / "coding" / "zhang2026_paper.txt").read_text().splitlines()
ZSUB = {}
for lo, hi, key in ((357, 418, "cause"), (505, 595, "symptom")):
    for line in P[lo:hi]:
        m = re.match(r"\s*•\s+(.+?)\s{2,}.*?(\d+)\s+([\d.]+)%\s*$", line)
        if m:
            ZSUB[(key, m.group(1).strip())] = float(m.group(3))
tex = lambda s: s.replace("&", "\\&").replace("%", "\\%").replace("†", "$^\\dagger$")
name = lambda s: tex(s) + ("$^\\dagger$" if s in NEW else "")
pc = lambda n: f"{n / N:.1%}".replace("%", "\\%")
zp = lambda v: "--" if v is None else f"{v:.1f}\\%"


def table(path, caption, label, head, rows):
    body = "\n".join(rows)
    (HERE / "out" / path).write_text(f"""\\begin{{table*}}[t]
\\centering
\\caption{{{caption}}}
\\label{{{label}}}
\\scriptsize
\\setlength{{\\tabcolsep}}{{3pt}}
\\renewcommand{{\\arraystretch}}{{0.8}}
\\setlength{{\\aboverulesep}}{{1pt}}\\setlength{{\\belowrulesep}}{{1pt}}
\\begin{{tabularx}}{{\\textwidth}}{{@{{}}lXrrr@{{}}}}
\\toprule
\\textbf{{{head}}} & \\textbf{{Description}} & \\textbf{{\\#}} & \\textbf{{\\%}} & \\textbf{{\\citet{{zhang2026pitfalls}}}} \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabularx}}
\\end{{table*}}
""")


def flat(key, zh, order=None):
    c = C.Counter(key(r) for r in B)
    ks = order or [k for k, _ in c.most_common()]
    return [f"{name(k)} & {tex(DESC.get(k, ''))} & {c[k]} & {pc(c[k])} & {zp(zh.get(k))} \\\\" for k in ks if c[k]]


def nested(dim, zh, zkey):
    c = C.Counter(r[dim]["category"] for r in B)
    s = C.Counter((r[dim]["category"], r[dim]["subcategory"]) for r in B)
    rows, cats = [], [k for k, _ in c.most_common() if k != "Unknown"] + (["Unknown"] if c["Unknown"] else [])
    for k in cats:
        rows.append(
                    f"\\textbf{{{name(k)}}} & {tex(DESC.get(k, ''))} & \\textbf{{{c[k]}}} & \\textbf{{{pc(c[k])}}} & {zp(zh.get(k))} \\\\")
        for (cc, sub), n in sorted(s.items(), key=lambda x: -x[1]):
            if cc == k and sub:
                rows.append(f"\\quad {name(sub)} & & {n} & {pc(n)} & {zp(ZSUB.get((zkey, sub)))} \\\\")
    return rows


T = "($^\\dagger$: new in DSH; Zhang: share in Claude Code, Codex, and Gemini CLI~\\citep{zhang2026pitfalls})."
table("bug_types.tex", f"Types of the bugs reported in DSH Discussions {T}", "tab:rq3_types", "Bug Type",
      flat(lambda r: r["bug_type"], ZHANG["type"]))
table("root_causes.tex", f"Root causes of the bugs reported in DSH Discussions {T}", "tab:rq3_causes", "Root Cause",
      nested("root_cause", ZHANG["cause"], "cause"))
table("symptoms.tex", f"Symptoms of the bugs reported in DSH Discussions {T}", "tab:rq3_symptoms", "Symptom",
      nested("symptom", ZHANG["symptom"], "symptom"))
B2 = [dict(r, L=r["location"]["layer"]) for r in B]
B, B0 = B2, B
table("locations.tex", f"Architectural layers where the bugs reported in DSH Discussions occur {T}", "tab:rq3_locations",
      "Layer", flat(lambda r: r["L"], ZHANG["layer"]))
print(N, "bugs ->", ", ".join(p.name for p in sorted((HERE / "out").glob("*.tex"))), "| Zhang sub shares parsed:", len(ZSUB))
