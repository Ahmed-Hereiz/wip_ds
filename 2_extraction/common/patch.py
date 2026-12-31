"""Summarise a DSH patch file: what it inserts, overrides and disables.

Grammar (docs/user/develop/basic/publish.md, cordis-tutorial 06): a patch is a
YAML list of operations --
    - insert: [rows]                 add rows {id, name, config?, disabled?, inject?, group?, isolate?}
    - id: <row> + config: {...}      replace that row's whole config
    - id: <row> + disabled: ...      turn that row off (true, or a `!!js` expression)
    - id: <row> + anything else      other override (name, inject, ...)
`name: cordis:group` rows carry a nested row list in `config` (with `isolate:`),
and agent-preset rows carry one in `config.plugins`; both are walked.
"""

from __future__ import annotations

import re

from .util import OFFICIAL_SCOPE, JsExpr

# Official plugins that READ agent content (see docs/subsystems/*.md and the package READMEs).
AGENT_READERS = {
    "@deepseek-ai/dsh-mcp-client": "mcp",
    "@deepseek-ai/dsh-agent-preset": "preset",
    "@deepseek-ai/dsh-skill-filesystem": "skills",
    "@deepseek-ai/dsh-agent-instructions": "instructions",
    "@deepseek-ai/dsh-hooks-claude-code": "hooks_claude_code",
    "@deepseek-ai/dsh-hooks-codex": "hooks_codex",
    "@deepseek-ai/dsh-experimental-claude-code-mods": "claude_code_mods",
}
# `!!js` text that reaches outside the config. Reading an environment variable (an
# API key, a port) is the common, benign case and is counted apart from code that
# runs processes, loads modules, or touches the network or the filesystem.
JS_ENV = re.compile(r"process\.env")
JS_EXEC = re.compile(r"child_process|execFile|execSync|spawn|\bexec\(|fetch\(|require\(|import\(|"
                     r"getBuiltinModule|readFileSync|writeFileSync|\bfs\.", re.I)

EMPTY = {
    "patch_ops": 0, "rows_inserted": 0, "rows_nested": 0,
    "insert_self": 0, "insert_sibling": 0, "insert_official": 0, "insert_other": 0, "insert_local_path": 0,
    "groups": 0, "isolates": 0,
    "override_config": 0, "override_disable": 0, "override_other": 0,
    "override_ids": [], "disable_ids": [], "official_inserted": [], "other_inserted": [],
    "js_values": 0, "js_env": 0, "js_exec": 0,
    "agent_mcp": 0, "agent_preset": 0, "agent_skills": 0, "agent_instructions": 0,
    "agent_hooks_claude_code": 0, "agent_hooks_codex": 0, "agent_claude_code_mods": 0,
}


def _target_kind(name: str, self_name: str, siblings: set[str]) -> str:
    if name.startswith("cordis:"):
        return "group"
    if name.startswith((".", "/", "file:")) or re.match(r"^[A-Za-z]:[\\/]", name):
        return "local_path"
    base = "/".join(name.split("/")[:2]) if name.startswith("@") else name.split("/")[0]
    if self_name and base == self_name:
        return "self"
    if base in siblings:
        return "sibling"
    if name.startswith(OFFICIAL_SCOPE):
        return "official"
    return "other"


def _scan_js(value, s: dict) -> None:
    if isinstance(value, JsExpr):
        s["js_values"] += 1
        if JS_ENV.search(value):
            s["js_env"] += 1
        if JS_EXEC.search(value):
            s["js_exec"] += 1
    elif isinstance(value, dict):
        for v in value.values():
            _scan_js(v, s)
    elif isinstance(value, list):
        for v in value:
            _scan_js(v, s)


def _row(row: dict, s: dict, self_name: str, siblings: set[str], depth: int) -> None:
    s["rows_inserted" if depth == 0 else "rows_nested"] += 1
    name = row.get("name")
    name = str(name) if name is not None else ""
    kind = _target_kind(name, self_name, siblings) if name else "other"
    if kind == "group":
        s["groups"] += 1
    else:
        s[f"insert_{kind}"] += 1
        if kind == "official":
            s["official_inserted"].append(name)
        elif kind == "other":
            s["other_inserted"].append(name)
    if row.get("isolate"):
        s["isolates"] += 1
    reader = AGENT_READERS.get(name)
    if reader:
        s[f"agent_{reader}"] += 1
    cfg = row.get("config")
    if isinstance(cfg, dict) and ("customSkillDirs" in cfg or "bundledSkillDir" in cfg) and reader != "skills":
        s["agent_skills"] += 1
    children = cfg if isinstance(cfg, list) else (cfg.get("plugins") if isinstance(cfg, dict) else None)
    for child in children or []:
        if isinstance(child, dict) and "name" in child:
            _row(child, s, self_name, siblings, depth + 1)


def summarize_patch(docs: list, self_name: str = "", siblings: set[str] | None = None) -> dict:
    """docs: the parsed patch files of one bundle (or one profile layer), in order."""
    s = {k: (list(v) if isinstance(v, list) else v) for k, v in EMPTY.items()}
    siblings = siblings or set()
    for doc in docs:
        if not isinstance(doc, list):
            continue
        for op in doc:
            if not isinstance(op, dict):
                continue
            s["patch_ops"] += 1
            _scan_js(op, s)
            if "insert" in op:
                for row in op.get("insert") or []:
                    if isinstance(row, dict):
                        _row(row, s, self_name, siblings, 0)
            elif "id" in op:
                rid = str(op["id"])
                if "disabled" in op and op.get("disabled") not in (False, None):
                    s["override_disable"] += 1
                    s["disable_ids"].append(rid)
                elif "config" in op:
                    s["override_config"] += 1
                    s["override_ids"].append(rid)
                else:
                    s["override_other"] += 1
                    s["override_ids"].append(rid)
                reader = AGENT_READERS.get(str(op.get("name", "")))
                if reader:
                    s[f"agent_{reader}"] += 1
    for k in ("override_ids", "disable_ids", "official_inserted", "other_inserted"):
        s[k] = sorted(set(s[k]))
    return s
