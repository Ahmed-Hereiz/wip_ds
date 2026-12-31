"""Shared logic for RQ3 -- what third-party bundles build, and how they relate to the DSH core.

Population: third-party bundles (fixtures/examples excluded) in the cloned repositories, i.e. repos
with more than 10 stars. Every fact is read at the commit where the bundle was collected.

Inputs (all built by the b*_ scripts of this folder)
  out/official/<tag>/...        official bundle patches at every DSH release tag (b1_official_trees.py)
  out/official_packages.csv     official package name -> source category (packages/<category>/...)
  out/tags.csv                  release tag -> date
  out/snapshot.jsonl            per bundle: commit date, package.json, patch texts, README head (b2_snapshot.py)
  out/code_mechanisms.csv       per bundle: DSH extension points the loaded code uses (code_scan.py)

The patch semantics are a port of DSH's own `applyEntryPatches`
(vendor/include/src/index.ts @ 22ddee3): insert appends rows (to the root or into a group),
`- id: X` sets keys on the row X, a patch whose id is not found or whose `name` differs from the
row's is skipped with a warning. Rows inside a preset's `config.plugins` are not indexed, so they
cannot be targeted by id.
"""

from __future__ import annotations

import bisect
import collections
import copy
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))                     # RQs/common.py (figures, report)
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("extract_util", PROJECT / "2_extraction" / "common" / "util.py")
_util = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_util)
JsExpr, load_patch = _util.JsExpr, _util.load_patch      # the tag-tolerant YAML loader of the extraction

OUTDIR = HERE / "out"
OFFICIAL = "@deepseek-ai/"
PROFILE_WEB = ["base", "web-app"]          # what `dsh` (the web profile) loads, in order
csv.field_size_limit(10**9)


# ------------------------------------------------------------------ population --
# Test/demo packages the stage-1 fixture rule misses (e.g. a benchmark's 28 task solutions): scaffold scopes
# or a benchmark/ folder in the path.
TEST_BUNDLE = re.compile(r"^@(bench|demo|fixture|local|example|test)s?/|(^|/)benchmarks?/")


def population() -> list[dict]:
    """Bundles (bundles.csv rows) in cloned repos; fixtures, examples and test/demo packages excluded."""
    rows = list(csv.DictReader(open(PROJECT / "data" / "bundles.csv", encoding="utf-8")))
    ok = {c["repo"] for c in csv.DictReader(open(PROJECT / "data" / "clones.csv")) if c["clone_status"] == "ok"}
    return [r for r in rows if r["path_kind"] != "fixture_or_example" and r["repo"] in ok and not TEST_BUNDLE.search(
        r["name"] + " " + r["path"])]


def snapshot() -> dict[str, dict]:
    return {s["bundle_id"]: s for s in map(json.loads, open(OUTDIR / "snapshot.jsonl", encoding="utf-8"))}


def code() -> dict[str, dict]:
    return {r["bundle_id"]: r for r in csv.DictReader(open(OUTDIR / "code_mechanisms.csv", encoding="utf-8"))}


# --------------------------------------------------------------- patch engine --
def _index(entries: list, idx: dict) -> None:
    for e in entries:
        if not isinstance(e, dict):
            continue
        if e.get("id"):
            idx[str(e["id"])] = e
        if e.get("group") and isinstance(e.get("config"), list):
            _index(e["config"], idx)


def apply_patches(entries: list, patches: list, log: list | None = None) -> list:
    """DSH's applyEntryPatches. `log` receives (patch_index, outcome) per patch."""
    entries = copy.deepcopy(entries)
    idx: dict = {}
    _index(entries, idx)
    for i, p in enumerate(patches or []):
        if not isinstance(p, dict):
            log is not None and log.append((i, "malformed"))
            continue
        pid, ins, name = p.get("id"), p.get("insert"), p.get("name")
        if ins:
            ins = copy.deepcopy([x for x in ins if isinstance(x, dict)] if isinstance(ins, list) else [])
            if pid:
                t = idx.get(str(pid))
                if t is None or not t.get("group"):
                    log is not None and log.append((i, "insert_target_missing"))
                    continue
                if not isinstance(t.get("config"), list):
                    t["config"] = []
                t["config"].extend(ins)
            else:
                entries.extend(ins)
            _index(ins, idx)
            log is not None and log.append((i, "insert"))
            continue
        if not pid:
            log is not None and log.append((i, "no_id"))
            continue
        t = idx.get(str(pid))
        if t is None:
            log is not None and log.append((i, "not_found"))
            continue
        if name and name != t.get("name"):
            log is not None and log.append((i, "name_mismatch"))
            continue
        for k, v in p.items():
            if k not in ("id", "insert", "name"):
                t[k] = v
        log is not None and log.append((i, "applied"))
    return entries


def state(row: dict) -> str:
    d = row.get("disabled")
    if isinstance(d, JsExpr):
        return "conditional"
    return "off" if d else "on"


def walk(entries: list, parent: str = "", via: str = ""):
    """Yield (row, parent_id, via) for every row: via '' (top), 'group' (indexed), 'preset' (not indexed)."""
    for e in entries:
        if not isinstance(e, dict):
            continue
        yield e, parent, via
        cfg = e.get("config")
        if e.get("group") and isinstance(cfg, list):
            yield from walk(cfg, str(e.get("id")), "group" if via != "preset" else "preset")
        elif isinstance(cfg, dict) and isinstance(cfg.get("plugins"), list):
            yield from walk(cfg["plugins"], str(e.get("id")), "preset")


def parse(text: str) -> list:
    doc = load_patch(text)
    return doc if isinstance(doc, list) else []


# ------------------------------------------------------------ official trees --
class Official:
    """The official web-profile tree at every release tag, plus each package's source category."""

    def __init__(self):
        self.tags = [(t["tag"], datetime.fromisoformat(t["date"][:19])) for t in
                     csv.DictReader(open(OUTDIR / "tags.csv"))]
        self.tags.sort(key=lambda x: x[1])
        self.category = {r["name"]: r["category"] for r in csv.DictReader(open(OUTDIR / "official_packages.csv"))}
        self.tree, self.index, self.layers, self.all_ids = {}, {}, {}, collections.defaultdict(set)
        for tag, _ in self.tags:
            layers = []
            for b in PROFILE_WEB:
                man = json.load(open(OUTDIR / "official" / tag / b / "package.json"))
                pp = man["dsh"]["bundle"]["patch"]
                for f in [pp] if isinstance(pp, str) else pp:
                    layers += parse((OUTDIR / "official" / tag / b / f.lstrip("./")).read_text())
            self.layers[tag] = layers
            tree = apply_patches([], layers)
            self.tree[tag] = tree
            idx: dict = {}
            _index(tree, idx)
            self.index[tag] = idx
            for b in (OUTDIR / "official" / tag).iterdir():   # ids any official bundle defines (headless, sdk, ...)
                for f in b.glob("**/*.yml"):
                    for e, _, _ in walk([x for op in parse(f.read_text()) if isinstance(op, dict)
                                         for x in (op.get("insert") or []) if isinstance(x, dict)]):
                        if e.get("id"):
                            self.all_ids[str(e["id"])].add(tag)

    def tag_at(self, when: datetime) -> str:
        """The newest release published on or before `when` (the first one if earlier)."""
        dates = [d for _, d in self.tags]
        i = bisect.bisect_right(dates, when) - 1
        return self.tags[max(i, 0)][0]

    def names(self, tag: str) -> set[str]:
        return {str(e.get("name")) for e, _, _ in walk(self.tree[tag]) if e.get("name")}

    def cat_of_row(self, row: dict) -> str:
        n = str(row.get("name") or "")
        n = re.sub(r"/(client|tools|server)$", "", n)
        return self.category.get(n, "other" if n.startswith(OFFICIAL) else "third-party")


# ---------------------------------------------------- bundle vs. official tree --
SELF, SIBLING, OFFICIAL_DEFAULT, OFFICIAL_OPTIN, NEW_PRESET, OTHER = (
    "own", "sibling", "official_default_pkg", "official_optin", "new_preset", "other_bundle")


def classify(bundle: dict, snap: dict, off: Official, siblings: set[str]) -> dict:
    """Every operation of one bundle, judged against the official tree current at its commit."""
    tag = off.tag_at(datetime.fromisoformat(snap["commit_date"][:19]))
    tree, idx = off.tree[tag], off.index[tag]
    default_names = off.names(tag)
    ops = []
    for text in snap.get("patches", {}).values():
        try:
            ops += parse(text)
        except Exception:
            pass
    me = bundle["name"]
    own_ids: set[str] = set()
    out = collections.Counter()
    ev = []  # (kind, id, official category)
    for p in ops:
        if not isinstance(p, dict):
            continue
        if p.get("insert"):
            rows = [x for x in p["insert"] if isinstance(x, dict)] if isinstance(p["insert"], list) else []
            if p.get("id") and str(p["id"]) not in idx and str(p["id"]) not in own_ids:
                ev.append(("noop_unknown_group", str(p["id"]), ""))
                continue
            for x in rows:
                n = str(x.get("name") or "")
                rid = str(x.get("id") or "")
                if rid and rid in idx:
                    ev.append(("duplicate_id", rid, off.cat_of_row(idx[rid])))
                own_ids.add(rid)
                if n == "@deepseek-ai/dsh-agent-preset" or (isinstance(x.get("config"), dict) and isinstance(x["config"].get("plugins"), list)):
                    kind = NEW_PRESET
                elif n.startswith(OFFICIAL):
                    kind = OFFICIAL_DEFAULT if n in default_names else OFFICIAL_OPTIN
                elif n == me or n.startswith((".", "/")) or (me and n.startswith(me + "/")):
                    kind = SELF
                elif n in siblings:
                    kind = SIBLING
                else:
                    kind = OTHER
                ev.append(("insert_" + kind, rid, off.cat_of_row(x) if n.startswith(OFFICIAL) else ""))
                for e, _, _ in walk([x]):
                    if e.get("id"):
                        own_ids.add(str(e["id"]))
            continue
        pid = str(p.get("id") or "")
        if not pid:
            continue
        if pid in own_ids:
            ev.append(("tune_own", pid, ""))
            continue
        t = idx.get(pid)
        if t is None:
            kind = "noop_other_version" if pid in off.all_ids else "noop_unknown_id"
            ev.append((kind, pid, ""))
            continue
        if p.get("name") and p["name"] != t.get("name"):
            ev.append(("noop_name_mismatch", pid, off.cat_of_row(t)))
            continue
        cat, st = off.cat_of_row(t), state(t)
        if "disabled" in p:
            d = p["disabled"]
            if isinstance(d, JsExpr) or d:
                ev.append(("noop_already_off" if st == "off" else "disable", pid, cat))
            else:
                ev.append(("enable" if st == "off" else "noop_already_on", pid, cat))
        if "config" in p:
            if pid == "agent-preset-registry" and isinstance(p["config"], dict) and \
                    p["config"].get("default") not in (None, (t.get("config") or {}).get("default")):
                ev.append(("change_default_preset", pid, cat))
            elif st == "off" and "disabled" not in p:
                ev.append(("override_inactive", pid, cat))
            else:
                ev.append(("override", pid, cat))
        if pid == "ui-agent-preset" and p.get("disabled") is True:
            ev.append(("remove_preset_switch", pid, cat))
    for k, _, _ in ev:
        out[k] += 1
    return {"tag": tag, "events": ev, "counts": out}


EFFECTIVE = {"override", "disable", "enable", "change_default_preset", "remove_preset_switch"}
NOOP = {"noop_already_off", "noop_already_on", "noop_other_version", "noop_unknown_id",
        "noop_name_mismatch", "noop_unknown_group", "override_inactive"}
IDENTITY = {"change_default_preset", "remove_preset_switch"}
OWN_BASE = 5   # official ids re-inserted: a copy of the base, meant to replace dsh-base


def level(c: dict) -> tuple[str, list[str]]:
    """L0-L4 from the classified operations. Returns (level, official categories changed)."""
    ev = c["events"]
    cats = sorted({cat for k, _, cat in ev if k in EFFECTIVE and cat})
    kinds = {k for k, _, _ in ev}
    persona = any(k == "override" and i in ("system-prompt", "persona") for k, i, _ in ev)
    identity = bool(kinds & IDENTITY) or persona
    if identity and len(cats) >= 2:
        return "L4 new harness", cats
    if c["counts"]["duplicate_id"] >= OWN_BASE:   # re-inserts official ids: loaded instead of dsh-base
        return "L4 new harness", sorted({cat for k, _, cat in ev if k == "duplicate_id" and cat})
    if "insert_new_preset" in kinds:
        return "L3 alternative mode", cats
    if kinds & {"disable", "remove_preset_switch"}:
        return "L2 replace/remove", cats
    if kinds & EFFECTIVE:
        return "L1 re-tune", cats
    return "L0 add-on", cats


LEVELS = ["L0 add-on", "L1 re-tune", "L2 replace/remove", "L3 alternative mode", "L4 new harness"]


def gh(repo: str, commit: str, path: str = "", kind: str = "tree") -> str:
    return f"https://github.com/{repo}/{kind}/{commit}/{path}".rstrip("/")


# ------------------------------------------------------------ SAYS: purpose --
# Codebook built from a random sample of 70 descriptions (seed 11). Each category is scored on the
# bundle's own words: name and description (weight 2), keywords (1), README head (0.5, first 800 chars).
# Held-out check (validate_purpose.py): 70% agreement with hand labels -- provisional, see f2.
# The highest score wins; ties go to the earlier (more specific) category. No match -> "Unclear".
PURPOSES = [
    ("Alternative front end / app", r"\btui\b|terminal ui|desktop app|\bcli\b|front.?end|workbench|standalone|own (web)?ui|独立|客户端|桌面|surface bundle|distribution|发行|前端|replac\w* (the )?official (web|ui|surface)"),
    ("Security & safety", r"secur|guard|permission|sandbox|pentest|red.?team|vault|audit|safe|jailbreak|破甲|refusal|安全|渗透"),
    ("Model access", r"provider|\bllm\b|model[s]? (from|through|via)|gateway|api.?key|openai|anthropic|gemini|qwen|kimi|glm|ollama|openrouter|free model|coding plan|subscription|模型|中转"),
    ("Memory & knowledge", r"memor|recall|knowledge|\brag\b|embedding|vector|记忆|知识"),
    ("Persona & presets", r"persona|preset|character|roleplay|role.?play|tavern|人设|角色|预设|酒馆|girl|娘|waifu"),
    ("Channels & remote access", r"wechat|weixin|\bqq\b|telegram|discord|slack|feishu|lark|dingtalk|whatsapp|mobile|android|remote|tunnel|tailscale|auth|login|飞书|微信|钉钉|远程"),
    ("Ecosystem tooling", r"market|(plugin|skill|mcp|profile)s?\b.{0,12}manag|install|catalog|undo|rollback|marketplace|市场|插件管理"),
    ("Domain work", r"office|ppt|excel|docx|word document|pdf|trading|stock|financ|science|research|paper|chem|physic|math|medic|health|legal|gov|政务|公文|design|novel|小说|education|teach|game|music|video|image gen|drawing|论文"),
    ("Coding & dev workflow", r"\bgit\b|github|code review|coding|\blsp\b|refactor|debug|test|worktree|plan(ning)?\b|workflow|task|lint|编程|代码"),
    ("Monitoring & usage", r"usage|stats|statistic|token count|balance|cost|spend|\bperf\b|性能|hud\b|telemetry|monitor|status light|用量|统计|余额"),
    ("Look & feel", r"skin|theme|wallpaper|\bpet\b|live2d|font|color|皮肤|主题|壁纸|桌宠|style"),
    ("Tools & integrations", r"search|rss|news|feed|browser|crawl|scrap|fetch|computer.?use|mcp|api|tool|integrat|connect|database|storage|deploy|image|ocr|vision|speech|voice|tts|集成|工具"),
    ("UI features", r"sidebar|panel|\bui\b|widget|session|composer|chat view|layout|navigation|侧栏|界面|面板|会话"),
]
_PURPOSE_RX = [(p, re.compile(rx, re.I)) for p, rx in PURPOSES]


def purpose(manifest: dict, readme: str = "") -> tuple[str, dict]:
    m = manifest if isinstance(manifest, dict) else {}
    kw = m.get("keywords") if isinstance(m.get("keywords"), list) else []
    fields = [(str(m.get("name", "")).replace("-", " "), 2), (str(m.get("description", "")), 2),
              (" ".join(map(str, kw)), 1), (re.sub(r"<[^>]+>|\(http[^)]*\)", " ", readme or "")[:800], .5)]
    score = {}
    for p, rx in _PURPOSE_RX:
        s = sum(w * len(rx.findall(t)) for t, w in fields)
        if s:
            score[p] = s
    if not score:
        return "Unclear", score
    best = max(score.values())
    return next(p for p, _ in PURPOSES if score.get(p) == best), score


PURPOSE_ORDER = [p for p, _ in PURPOSES] + ["Unclear"]


# ------------------------------------------------------------ CODE: depth --
# Groups of DSH extension points (docs/architecture.md "Where new behavior goes", code_scan.py).
SURFACE = ["tools", "commands", "skills", "system_prompt", "ui_slots", "chat_nodes", "settings_forms", "theme_css", "http_routes"]
LOOP = ["intercept_loop", "inject_context", "drive_agents", "session_events"]
SWAP = ["model_provider", "fs_provider", "session_store", "exec_backend"]
DEPTHS = ["no DSH API found", "surface", "hooks the loop", "own service", "swaps a core seam"]


def code_depth(r: dict | None) -> str | None:
    """Deepest extension point the loaded code reaches; None when the bundle has no code to read."""
    if not r or r.get("source_kind") in (None, "", "none"):
        return None
    t = lambda k: r.get(k) == "True"
    if any(t(k) for k in SWAP):
        return "swaps a core seam"
    if t("provides_service"):
        return "own service"
    if any(t(k) for k in LOOP):
        return "hooks the loop"
    if any(t(k) for k in SURFACE):
        return "surface"
    return "no DSH API found"


def table(name: str) -> list[dict]:
    return list(csv.DictReader(open(OUTDIR / name, encoding="utf-8")))


# ------------------------------------------------------- COMPOSITION: components --
# The DSH counterpart of the Claude Code plugin component analysis (wip-software_for_agents/3_rq1: skills,
# commands, agents, hooks, .mcp.json, .lsp.json, settings.json). A component counts only when DSH loads it:
# a file in the repo is not enough (DSH does not discover skills inside packages, for example).
COMPONENTS = [
    ("plugin code", "a Cordis plugin of its own: the bundle mounts its own package and has code DSH loads"),
    ("web client", "a browser half: dsh.client in package.json"),
    ("tools", "model-facing tools (defineTool / ctx.tools.register)"),
    ("commands", "slash commands (ctx.commands.register)"),
    ("skills", "SKILL.md files the bundle ships AND makes DSH load (customSkillDirs / bundledSkillDir / ctx.skills)"),
    ("prompt sections", "system-prompt sections (ctx.systemPrompt.section/context)"),
    ("loop hooks", "agent/tool/approval/llm event handlers, context injection"),
    ("agent presets", "agent preset rows (an agent = persona + tool set)"),
    ("MCP servers", "dsh-mcp-client rows (one per MCP server) or the MCP SDK in code"),
    ("services", "a Cordis service of its own (ctx.provide / extends Service)"),
    ("model providers", "LLM adapters on ctx.llm"),
    ("core patches", "effective changes to official rows (override / disable / default preset)"),
    ("CLI", "a `bin` entry in package.json"),
]
COMPONENT_NAMES = [c for c, _ in COMPONENTS]
_SKILL = re.compile(r"(^|/)SKILL\.md$", re.I)
_SKILL_LOAD = re.compile(r"customSkillDirs|bundledSkillDir")


def shipped(manifest: dict, path: str) -> bool:
    """Whether npm would pack `path` (package.json `files`; no `files` = everything)."""
    import fnmatch
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list) or not files:
        return True
    for f in files:
        f = str(f).lstrip("./").rstrip("/")
        if not f or path == f or path.startswith(f + "/") or fnmatch.fnmatch(path, f) or fnmatch.fnmatch(path, f + "/**"):
            return True
    return False


def components(bundle: dict, snap: dict, files: list[str], mount: dict, code_row: dict | None) -> dict[str, int]:
    """Number of instances of each DSH component type in one bundle (0 = absent)."""
    man = snap["manifest"] if isinstance(snap["manifest"], dict) else {}
    dsh = man.get("dsh") if isinstance(man.get("dsh"), dict) else {}
    patch = "\n".join(snap["patches"].values())
    T = lambda k: bool(code_row) and code_row.get(k) == "True"
    has_code = bool(code_row) and code_row.get("source_kind") not in (None, "", "none")
    skill_files = [f for f in files if _SKILL.search(f) and shipped(man, f)]
    loads_skills = bool(_SKILL_LOAD.search(patch)) or T("skills")
    tools = [t for t in (code_row or {}).get("tool_names", "").split("|") if t]
    return {
        "plugin code": int(has_code and int(mount["insert_own"]) + int(mount["insert_sibling"]) > 0),
        "web client": int(isinstance(dsh.get("client"), dict)),
        "tools": len(tools) or int(T("tools")),
        "commands": int(T("commands")),
        "skills": len(skill_files) if loads_skills else 0,
        "prompt sections": int(T("system_prompt")),
        "loop hooks": int(T("intercept_loop") or T("inject_context")),
        "agent presets": int(mount["insert_new_preset"]),
        "MCP servers": int(bundle.get("agent_mcp") or 0) or int(T("mcp_sdk")),
        "services": int(T("provides_service")),
        "model providers": int(T("model_provider")),
        "core patches": int(mount["effective"]),
        "CLI": int(bool(man.get("bin"))),
    }


def files_index() -> dict[str, list[str]]:
    return {x["bundle_id"]: x["files"] for x in map(json.loads, open(OUTDIR / "files.jsonl", encoding="utf-8"))}
