"""Single place where every constant and input path lives.

Mirrors the layout convention of ../pipeline/common/paths.py: nothing else in
this pipeline may hardcode a path, a GitHub API constant, or the cutoff date.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------- layout ----
ROOT = Path(__file__).resolve().parents[1]          # .../dsh-plugin/1_collection
OUTPUT_DIR = ROOT / "output"
LOG_DIR = ROOT / "logs"
SHARED_DIR = OUTPUT_DIR / "_shared"

for _p in (OUTPUT_DIR, LOG_DIR, SHARED_DIR):
    _p.mkdir(parents=True, exist_ok=True)


def ecosystem_dir(ecosystem: str) -> Path:
    """Return (and create) output/<ecosystem>_repos/, with raw/ inside it."""
    d = OUTPUT_DIR / f"{ecosystem}_repos"
    (d / "raw").mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------- github -----
GITHUB_API = "https://api.github.com"
CODE_SEARCH_API = f"{GITHUB_API}/search/code"

# Maximum number of results GitHub will actually let us page through for one
# query bucket (same limit the original mining script split around).
MAX_RESULTS_PER_QUERY = 700
PER_PAGE = 100
MAX_GITHUB_PAGES = 10
REQUEST_TIMEOUT = 15

# npm package names add "@" (scope), "/" (scope separator) and "." to the
# original marketplace alphabet. Verified live 2026-10-22: 5,600 of 11,744
# hits have a scoped name ("name": "@..."), and "@deepseek-ai/" alone is
# 1,192 > 700, so without these characters about half the population would
# be dropped silently at the first split.
ALPHANUM = "abcdefghijklmnopqrstuvwxyz0123456789-_@/."

# Default content anchor used to shard oversized query buckets by prefix.
# All target schemas (marketplace.json / plugin.json across every ecosystem
# in scope) declare "name" as a top-level string field, so this is a safe
# default; a collector can override it if a given schema differs.
DEFAULT_CONTENT_ANCHOR = '"name": "'

# ----------------------------------------------------------- github tokens --
# Same token-provisioning convention as ../pipeline/common/gh.py: prefer this
# repo's own .env, which holds your GitHub tokens.
_ENV_CANDIDATES = [
    ROOT / ".env",
]


def load_github_tokens() -> list[str]:
    """Return the GitHub tokens to rotate through, minus any GitHub rejects.

    A dead token is not harmless here: when the live tokens run out of
    code-search quota, rotation keeps landing on the dead one and the search
    aborts on repeated 401s (happened 2026-10-22 with 1 of 5 tokens dead).
    So every token is checked once against /rate_limit and 401s are dropped.
    """
    import logging

    import requests

    good = []
    for i, tok in enumerate(_load_raw_tokens(), 1):
        try:
            r = requests.get(f"{GITHUB_API}/rate_limit", headers={"Authorization": f"token {tok}"}, timeout=REQUEST_TIMEOUT)
        except requests.RequestException:
            good.append(tok)  # network trouble is not proof the token is dead
            continue
        if r.status_code == 401:
            logging.warning("GitHub token #%d in the pool is rejected (401 Bad credentials) -- skipped", i)
        else:
            good.append(tok)
    return good


def _load_raw_tokens() -> list[str]:
    """Return the list of GitHub tokens to rotate through, unchecked.

    Checks GITHUB_TOKENS / GITHUB_TOKEN in the environment first, then reads
    GITHUB_TOKENS= out of the first .env candidate that exists.
    """
    env_tokens = os.getenv("GITHUB_TOKENS")
    if env_tokens:
        return [t.strip() for t in env_tokens.split(",") if t.strip()]

    single = os.getenv("GITHUB_TOKEN")
    if single:
        return [single]

    import re

    for env_path in _ENV_CANDIDATES:
        if not env_path.exists():
            continue
        m = re.search(r"GITHUB_TOKENS\s*=\s*(.+)", env_path.read_text(encoding="utf-8"))
        if m:
            v = m.group(1).strip().strip('"').strip("'")
            toks = [t.strip() for t in v.split(",") if t.strip()]
            if toks:
                return toks
    return []
