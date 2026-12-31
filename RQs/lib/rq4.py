"""Shared logic for RQ4 -- agent plugins in DSH: skills, MCP servers, agent presets, AGENTS.md instructions,
and bridges to Claude Code / Codex (hooks bridges, Claude Code mods, Claude Code / Codex as subagents).

Population and parsing come from RQ3 (rq3.py): bundles in repos >10 stars at the collected commit, and the
DSH patch semantics. A component counts as DELIVERED only when it is the bundle's (or the user's) own content:
  skills        SKILL.md files shipped AND pointed to the skill loader (rq3.components)
  MCP servers   dsh-mcp-client rows the bundle inserts (one row = one server)
  agent presets preset rows the bundle inserts with its own id (copies of the official standard / minimal /
                ptc / cordis presets are not new agents)
  instructions  dsh-agent-instructions rows outside a preset, or with a config other than maxBytes
                (inside a copied preset it is the official reader, not the bundle's instructions)
  bridges       rows of the Claude Code / Codex bridge packages; Claude Code / Codex subagents only as the opt-in
                package or a top-level row (the official presets of 0.1.7-alpha.1 .. 0.2.1-alpha.1 contained
                them, so rows inside a copied preset are not the author's choice)
Profiles: the user's own patch layer (prelim/user_patches.jsonl) and the bundles the profile lists.
"""

from __future__ import annotations

import collections
import csv
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(HERE))
import rq3  # noqa: E402

OUTDIR = HERE / "out"
OFFICIAL_PRESETS = {"preset-standard", "preset-minimal", "preset-ptc", "preset-cordis", "agent-presets"}
BRIDGES = {
    "Claude Code hooks bridge": r"dsh-hooks-claude-code",
    "Codex hooks bridge": r"dsh-hooks-codex",
    "Claude Code mods": r"claude-code-mods",
}
SUBAGENT_PROVIDER = re.compile(r"^(claude-code|codex|openai-codex)$")
AGENT_ROWS = {  # official rows that make up the agent, grouped for reporting
    "skills": r"^(skill-filesystem|tool-skill)$",
    "AGENTS.md instructions": r"^agent-instructions$",
    "MCP": r"mcp",
    "agent presets": r"^(agent-preset-registry|ui-agent-preset|preset-.*|agent-presets)$",
    "persona / system prompt": r"^(system-prompt|persona)$",
    "subagents": r"subagent",
    "default model": r"^agent-default-model$",
}
COMPONENTS = ["skills", "MCP servers", "agent presets", "AGENTS.md instructions", "Claude Code / Codex bridges"]


def ops_of(texts) -> list:
    ops = []
    for t in texts:
        try:
            ops += rq3.parse(t)
        except Exception:
            pass
    return [o for o in ops if isinstance(o, dict)]


def agent_parts(texts) -> dict:
    """Own agent components in one patch layer: counts, plus the raw rows for MCP servers and presets."""
    ops = ops_of(texts)
    rows = [x for op in ops for x in (op.get("insert") or []) if isinstance(x, dict)] \
        if ops else []
    out = {"mcp": [], "presets": [], "instructions": 0, "bridges": collections.Counter(), "skill_dirs": 0,
           "persona": 0, "ops": ops, "id_ops": []}
    for op in ops:                                   # `- id: X` on an existing row: what the layer changes
        if op.get("insert") or not op.get("id"):
            continue
        cfg = op.get("config") if isinstance(op.get("config"), dict) else {}
        kind = "disable" if op.get("disabled") is True or isinstance(op.get("disabled"), rq3.JsExpr) else \
            "enable" if op.get("disabled") is False else "override config" if "config" in op else "other"
        out["id_ops"].append((str(op["id"]), kind))
        if op["id"] == "skill-filesystem" and {"customSkillDirs", "bundledSkillDir"} & set(cfg):
            out["skill_dirs"] += 1
        if op["id"] == "agent-instructions" and set(cfg) - {"maxBytes"}:
            out["instructions"] += 1
        if SUBAGENT_PROVIDER.match(str(cfg.get("provider", ""))):
            out["bridges"]["Claude Code / Codex as subagent"] += 1
    for e, parent, via in rq3.walk(rows):
        n = str(e.get("name", ""))
        cfg = e.get("config") if isinstance(e.get("config"), dict) else {}
        if n == "@deepseek-ai/dsh-mcp-client":
            out["mcp"].append(cfg)
        elif n == "@deepseek-ai/dsh-agent-instructions" and (via == "" or set(cfg) - {"maxBytes"}):
            out["instructions"] += 1
        elif n == "@deepseek-ai/dsh-persona" and via == "":
            out["persona"] += 1
        if n == "@deepseek-ai/dsh-skill-filesystem" and ({"customSkillDirs", "bundledSkillDir"} & set(cfg)):
            out["skill_dirs"] += 1
        for lab, rx in BRIDGES.items():
            if re.search(rx, n):
                out["bridges"][lab] += 1
        # Claude Code / Codex subagent rows inside a preset are mostly copies of the official presets of
        # 0.1.7-alpha.1 .. 0.2.1-alpha.1, which shipped them; only a top-level row or the opt-in package counts
        if re.search(r"dsh-subagent-(claude-code|codex)", n) or \
                (via == "" and SUBAGENT_PROVIDER.match(str(cfg.get("provider", "")))):
            out["bridges"]["Claude Code / Codex as subagent"] += 1
        if via != "preset" and str(e.get("id")) not in OFFICIAL_PRESETS and \
                (n == "@deepseek-ai/dsh-agent-preset" or isinstance(cfg.get("plugins"), list)):
            out["presets"].append(e)
    return out


def mcp_runtime(cfg: dict) -> str:
    """How an MCP server is started: the launcher of a stdio command, or 'remote (http/sse)'."""
    t = str(cfg.get("transport", "")).lower()
    if t in ("http", "sse", "streamable-http", "streamablehttp") or cfg.get("url"):
        return "remote (HTTP / SSE)"
    cmd = str(cfg.get("command", "")).strip().split("/")[-1].lower()
    if cmd in ("npx", "pnpm", "bunx", "bun", "yarn"):
        return "npx / bunx (npm package)"
    if cmd in ("uvx", "uv", "pipx"):
        return "uvx (Python package)"
    if cmd in ("node", "deno"):
        return "node (local script)"
    if cmd.startswith("python"):
        return "python (local script)"
    if cmd in ("docker", "podman"):
        return "docker"
    return "other binary" if cmd else "not set"


def profiles() -> list[dict]:
    """Real user profiles (tests/examples excluded) with their user-layer patch text."""
    patches = {u["html_url"]: u for u in map(json.loads, open(EXP.parent / "prelim" / "user_patches.jsonl"))}
    rows = list(csv.DictReader(open(EXP.parent / "data" / "profiles.csv", encoding="utf-8")))
    out = []
    for p in rows:
        if p["context"] == "test_or_example":
            continue
        u = patches.get(p["html_url"], {})
        p["user_patch_text"] = u.get("text", "") if u.get("status") == "ok" else ""
        out.append(p)
    return out


def official_standard_tools(tag: str = "dsh-v0.2.1-rc.2") -> set[str]:
    off = rq3.Official()
    for e, _, _ in rq3.walk(off.tree[tag]):
        if e.get("id") == "preset-standard":
            return {str(x.get("id")) for x in e["config"]["plugins"] if isinstance(x, dict)}
    return set()
