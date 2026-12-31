#!/usr/bin/env python3
"""RQ3 part 3 -- what bundle CODE does: which DSH extension points it uses.

Read-only over the clones (repos with >10 stars). For each bundle (fixtures
removed) the source files under its directory are read at the COLLECTED commit,
so code and patch describe the same snapshot. Sub-directories that hold another
bundle of the same repo are left out, so a monorepo root does not absorb its
children. Source (src/, *.ts) is preferred; built output (lib/, dist/) is used
only when a bundle ships nothing else.

Mechanisms follow DSH's own extension-point table ("Where new behavior goes",
docs/architecture.md) plus the client slot API used by the official ui-* packages.
Nothing is executed; files are read with `git show`.

    python3 code_scan.py            # on sail, inside run_sail.sh
Out: out/code_mechanisms.csv (one row per bundle), out/code_summary.txt
"""

from __future__ import annotations

import collections
import csv
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

csv.field_size_limit(10**9)
HERE = Path(__file__).resolve().parent
PROJECT = Path(os.getenv("DSH_PROJECT", HERE.parents[1]))
CLONES = Path(os.getenv("DSH_CLONES", Path.home() / "dsh_clones"))
OUT = HERE / "out"
OUT.mkdir(exist_ok=True)

SRC = re.compile(r"\.(ts|tsx|mts|cts|js|mjs|cjs|jsx)$")
NEVER = re.compile(r"(^|/)(node_modules|\.git|coverage|fixtures?|examples?|__tests__|tests?)(/|$)|\.d\.ts$|\.(test|spec)\.")
BUILT = re.compile(r"(^|/)(lib|dist|build|out)(/|$)")
CLIENT = re.compile(r"(^|/)client(/|\.)|(^|/)(web|browser|ui)/")
MAX_FILES, MAX_BYTES = 150, 300_000

# --- server side: DSH extension points (architecture.md "Where new behavior goes") ---
SERVER = {
    "tools":            r"\bdefineTool\(|ctx\.tools\.register\(",
    "model_provider":   r"ctx\.llm\.register\w*\(|LlmAdapter\b|registerConfigurableProviders",
    "commands":         r"ctx\.commands\.register\(",
    "intercept_loop":   r"ctx\.(?:on|once|serial|parallel|bail|waterfall)\(\s*['\"`](?:agent|tools|approval|llm|turn)/",
    "session_events":   r"ctx\.(?:on|once)\(\s*['\"`]session/|SessionEventMap\b",
    "inject_context":   r"\bagent\w*\.inject\(",
    "system_prompt":    r"ctx\.systemPrompt\.(?:section|context)\(",
    "skills":           r"ctx\.skills\.register\w*\(",
    "drive_agents":     r"ctx\.agents\.(?:create|resume|send|prompt)\(",
    "exec_backend":     r"ctx\.(?:shell|terminals|sandbox|subprocess)\.register\w*\(",
    "fs_provider":      r"ctx\.fs\.register\w*\(|ctx\.(?:on|serial|bail)\(\s*['\"`]fs/",
    "jobs":             r"ctx\.jobs\.register\(",
    "session_store":    r"\bSessionPersistence\b|ctx\.sessionTitle\b",
    "webhook":          r"ctx\.webhookRuntime\b",
    "provides_service": r"ctx\.provide\(|extends\s+Service\b|ctx\.reflect\.provide\(",
    "http_routes":      r"ctx\.(?:server|router|webserver|webServer|http)\.\w+\(|\bexpress\(\)|new\s+Koa\(",
}
# --- client side: the slot API of the official ui-* packages ---
CLIENT_MECH = {
    "ui_slots":         r"ctx\.slots\.(?:register|inject)\(|ctx\.sidebarRight\w*\.|ctx\.shortcuts\.register\(",
    "chat_nodes":       r"ConversationNodeDefinition\b|ctx\.documentPreviews\.register\(",
    "settings_forms":   r"ctx\.configForms\.",
    "theme_css":        r"\.css['\"]|<style|--dsh-[\w-]+\s*:",
}
# --- reaching outside DSH ---
OUTSIDE = {
    "network":          r"\bfetch\(|\baxios\b|\bundici\b|https?\.request\(|new\s+WebSocket\(",
    "spawns_process":   r"child_process|\bspawn\(|\bexecFile\w*\(|\bexecSync\(",
    "mcp_sdk":          r"@modelcontextprotocol/sdk",
}
ALL = {**SERVER, **CLIENT_MECH, **OUTSIDE}
PAT = {k: re.compile(v) for k, v in ALL.items()}
EVENT = re.compile(r"ctx\.(?:on|once|serial|parallel|bail|waterfall)\(\s*['\"`]([\w:/.-]+)['\"`]")
TOOLNAME = re.compile(r"defineTool\(\s*\{[^}]{0,400}?\bname\s*:\s*['\"`]([\w.:-]+)['\"`]", re.S)
CTXKEY = re.compile(r"\bctx\.([A-Za-z_$][\w$]*)")


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", str(CLONES / repo.replace("/", "__")), *args],
                          capture_output=True, text=True, errors="replace").stdout


IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(\s*|\brequire\s*\(\s*|^\s*import\s+)['"](\.{1,2}/[^'"]+)['"]""", re.M)
EXTS = ["", ".ts", ".tsx", ".mts", ".js", ".mjs", ".cjs", ".jsx", "/index.ts", "/index.tsx", "/index.js", "/index.mjs"]


def _norm(p: str) -> str:
    parts = []
    for x in p.split("/"):
        if x == "..":
            parts and parts.pop()
        elif x not in (".", ""):
            parts.append(x)
    return "/".join(parts)


def _entries(manifest: dict) -> list[str]:
    """Files DSH loads: `main`, every string under `exports` (incl. ./client), `module`."""
    out = [manifest.get("main"), manifest.get("module")]
    stack = [manifest.get("exports")]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return [e for e in out if isinstance(e, str) and SRC.search(e) and not e.endswith(".d.ts")]


def _resolve(spec: str, have: set[str]) -> str | None:
    """A built path (lib/x.js) maps to its source (src/x.ts) when the source exists."""
    cands = [spec]
    m = BUILT.search(spec)
    if m:
        cands.insert(0, re.sub(r"(^|/)(lib|dist|build|out)/", r"\1src/", spec, count=1))
    for c in cands:
        stem = re.sub(r"\.(m|c)?jsx?$", "", c)
        for e in EXTS:
            for x in (c + e, stem + e):
                if x in have:
                    return x
    return None


def reachable(r: dict, d: str, files: list[str]) -> tuple[list[str], str]:
    """Import graph from the package entries, inside the bundle dir. Falls back to all files."""
    import json
    have = set(files)
    try:
        manifest = json.loads(git(r["repo"], "show", f"{r['commit']}:{d}package.json"))
    except ValueError:
        manifest = {}
    todo = [x for e in _entries(manifest) if (x := _resolve(_norm(d + e), have))]
    seen: dict[str, str] = {}
    while todo and len(seen) < MAX_FILES:
        f = todo.pop()
        if f in seen:
            continue
        seen[f] = git(r["repo"], "show", f"{r['commit']}:{f}")[:MAX_BYTES]
        base = f.rsplit("/", 1)[0] + "/" if "/" in f else ""
        for spec in IMPORT.findall(seen[f]):
            x = _resolve(_norm(base + spec), have)
            if x and x not in seen:
                todo.append(x)
    if seen:
        return list(seen), "entry_graph"
    return [], "no_entry"


def scan(job: tuple[dict, list[str]]) -> dict:
    r, other_dirs = job
    d = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
    listing = git(r["repo"], "ls-tree", "-r", "--name-only", r["commit"], "--", d or ".").splitlines()
    files = [f for f in listing if SRC.search(f) and not NEVER.search(f[len(d):])
             and not any(f.startswith(o) for o in other_dirs)]
    used, how = reachable(r, d, files)
    src = [f for f in used if not BUILT.search(f[len(d):])]
    out = {"bundle_id": r["bundle_id"], "repo": r["repo"], "dir": r["dir"], "stars": r["repo_stars"],
           "name": r["name"], "has_client_manifest": r["has_client"], "files_total": len(files),
           "files_scanned": len(used), "scan_from": how,
           "source_kind": ("src" if src else "built") if used else "none"}
    if not used:
        return out
    server_txt, client_txt = [], []
    for f in used:
        t = git(r["repo"], "show", f"{r['commit']}:{f}")[:MAX_BYTES]
        (client_txt if CLIENT.search(f[len(d):]) else server_txt).append(t)
    s, c = "\n".join(server_txt), "\n".join(client_txt)
    both = s + "\n" + c
    for k in SERVER:
        out[k] = bool(PAT[k].search(s))
    for k in CLIENT_MECH:
        out[k] = bool(PAT[k].search(both))   # client code is not always in a client/ dir
    for k in OUTSIDE:
        out[k] = bool(PAT[k].search(both))
    out["events"] = sorted(set(EVENT.findall(both)))
    out["tool_names"] = sorted(set(TOOLNAME.findall(both)))[:40]
    out["ctx_keys"] = sorted(set(CTXKEY.findall(both)))
    out["uses_effect"] = "ctx.effect(" in both
    return out


def main() -> None:
    rows = [r for r in csv.DictReader(open(PROJECT / "data" / "bundles.csv")) if r["path_kind"] != "fixture_or_example"]
    ok = {c["repo"] for c in csv.DictReader(open(PROJECT / "data" / "clones.csv")) if c["clone_status"] == "ok"}
    rows = [r for r in rows if r["repo"] in ok]
    dirs = collections.defaultdict(set)
    for r in rows:
        dirs[r["repo"]].add("" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/")
    jobs = []
    for r in rows:
        mine = "" if r["dir"] in (".", "") else r["dir"].rstrip("/") + "/"
        jobs.append((r, [o for o in dirs[r["repo"]] if o != mine and o.startswith(mine)]))
    print(f"{len(jobs)} bundles in {len(ok)} cloned repos", flush=True)
    res = []
    with ThreadPoolExecutor(8) as pool:
        for i, x in enumerate(pool.map(scan, jobs), 1):
            res.append(x)
            if i % 250 == 0:
                print(f"  {i}/{len(jobs)}", flush=True)
    cols = ["bundle_id", "repo", "dir", "stars", "name", "has_client_manifest", "source_kind",
            "files_total", "files_scanned", "scan_from", *ALL, "uses_effect", "events", "tool_names", "ctx_keys"]
    with open(OUT / "code_mechanisms.csv", "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        for x in res:
            w.writerow({k: "|".join(v) if isinstance(v, list) else v for k, v in x.items()})
    print("wrote", OUT / "code_mechanisms.csv")


if __name__ == "__main__":
    sys.exit(main())
