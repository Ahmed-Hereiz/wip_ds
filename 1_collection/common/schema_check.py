"""Heuristic content validators for generic (non-path-scoped) code-search hits.

Some ecosystem leads are narrow by construction (a fixed nested path like
`.claude-plugin/marketplace.json`) and don't need validation -- a hit there
already IS the target file. Others are deliberately broad (GitHub Copilot's
bare `filename:marketplace.json` catch-all) and will match unrelated JSON
files that just happen to be named marketplace.json. Those need their content
checked before being attributed to an ecosystem, per the collection notes.

This is intentionally a loose heuristic, not a schema validator against any
one ecosystem's real JSON Schema -- documented as such so nobody downstream
mistakes "passed looks_like_marketplace()" for "conforms to spec".
"""

from __future__ import annotations

import json


def looks_like_marketplace(text: str | None) -> bool:
    """Loose check that *text* is JSON shaped like a plugin marketplace catalog."""
    if not text:
        return False
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return False
    if not isinstance(data, dict):
        return False
    has_name = isinstance(data.get("name"), str)
    has_plugins = isinstance(data.get("plugins"), list)
    has_owner_or_source = "owner" in data or "source" in data or "author" in data
    return has_plugins or (has_name and has_owner_or_source)


def looks_like_plugin(text: str | None) -> bool:
    """Loose check that *text* is JSON shaped like a single plugin manifest."""
    if not text:
        return False
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return False
    if not isinstance(data, dict):
        return False
    if not isinstance(data.get("name"), str):
        return False
    component_keys = (
        "version",
        "commands",
        "skills",
        "agents",
        "hooks",
        "mcpServers",
        "mcp",
        "description",
    )
    return any(k in data for k in component_keys)
