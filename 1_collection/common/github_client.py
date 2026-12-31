"""Thin GitHub REST + Code Search client with token rotation and rate-limit handling.

The retry/backoff/abuse-detection logic is ported unchanged from
../../plugins/wip-software_for_agents/1_collection/data_mining.py (github_get,
search) and helper.py (is_repository_blocked) -- same algorithm, just made
generic enough to hit any GitHub REST endpoint, not only /search/code.
"""

from __future__ import annotations

import base64
import logging
import time
from typing import Any

import requests

from common.config import (
    CODE_SEARCH_API,
    GITHUB_API,
    PER_PAGE,
    REQUEST_TIMEOUT,
)
from common.token_manager import TokenManager

session = requests.Session()

# GitHub Code Search has its OWN, much stricter rate-limit bucket (currently
# ~30 requests/min per token) than every other REST endpoint (~5000/hour).
# A single shared TokenManager would conflate the two: bursting through the
# search bucket would make a token's cached "remaining" look exhausted for
# ordinary REST calls (get_repo/get_contents/commits) too, even though those
# have plenty of quota left. Two separate managers keep the buckets isolated.
token_manager = TokenManager()          # REST: get_repo, get_contents, commits
search_token_manager = TokenManager()   # /search/code only

if token_manager.token_count() == 0:
    logging.warning(
        "No GitHub tokens found (checked GITHUB_TOKENS/GITHUB_TOKEN env vars and the "
        "known .env locations in common/config.py). Code search rate limits are very "
        "strict (~30/min per token) without auth."
    )


def _short(exc: Exception) -> str:
    """The useful tail of a requests exception (the full one repeats the URL and pool details)."""
    msg = str(exc)
    for key in ("NameResolutionError", "Read timed out", "Connection refused", "Connection reset", "SSLError"):
        if key in msg:
            return f"{type(exc).__name__}: {key}"
    return f"{type(exc).__name__}: {msg[:160]}"


def _is_repository_blocked(resp: requests.Response) -> bool:
    """True if *resp* is GitHub's 'Repository access blocked' 403 (DMCA etc.)."""
    if resp.status_code != 403:
        return False
    try:
        payload = resp.json()
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    return payload.get("message") == "Repository access blocked" or bool(payload.get("block"))


def github_get(
    url: str,
    params: dict | None = None,
    retries: int = 3,
    *,
    tm: TokenManager | None = None,
) -> requests.Response:
    """GET *url* handling retries, rate-limit waits, and abuse-detection backoff."""
    tm = tm or token_manager
    retries = max(1, retries)
    # A single bad/expired token shouldn't fail the whole request -- give
    # token-rotation its own budget (at least one attempt per known token)
    # separate from genuine retryable-error backoff.
    rotation_budget = max(retries, tm.token_count() + 1)
    delay = 1
    while True:
        resp = None
        for attempt in range(rotation_budget):
            # acquire() returns the token WITH the headers so the response can be
            # credited to the token that actually made the request. Under the
            # thread pool used by the metrics phase, reading it back from the
            # manager afterwards would race and credit another thread's token --
            # see TokenManager's docstring.
            headers, used_token = tm.acquire()
            if used_token is None:
                wait = tm.required_wait()
                if wait > 0:
                    logging.info("[quota] all %d tokens used their GitHub quota -- pausing %ss (normal: code search allows ~10 queries/min per token)", tm.token_count(), wait)
                    time.sleep(wait)
                    headers, used_token = tm.acquire()

            try:
                resp = session.get(url, headers=headers, params=params, timeout=REQUEST_TIMEOUT)
            except requests.RequestException as exc:
                logging.warning("[network] request failed (attempt %d/%d, retrying in %ss): %s", attempt + 1, rotation_budget, delay, _short(exc))
                if attempt < rotation_budget - 1:
                    time.sleep(delay)
                    delay *= 2
                    continue
                raise

            tm.update_rate_limit(resp.headers, token=used_token)

            if resp.status_code == 401 and attempt < rotation_budget - 1:
                logging.warning("401 for one token, rotating (attempt %d/%d)", attempt + 1, rotation_budget)
                continue

            if resp.status_code in (408, 422, 429) or resp.status_code >= 500:
                if attempt < rotation_budget - 1:
                    logging.warning(
                        "Retryable error %s for %s, retrying in %ss", resp.status_code, url, delay
                    )
                    time.sleep(delay)
                    delay *= 2
                    continue
            break

        if resp.status_code == 403 and _is_repository_blocked(resp):
            logging.warning("Repository access blocked for %s", url)
            return resp

        if resp.status_code == 403:
            retry_after = resp.headers.get("Retry-After")
            if retry_after:
                wait = int(retry_after) + 1
                logging.warning("Abuse detection triggered, sleeping %ss", wait)
                time.sleep(wait)
                continue

            wait = tm.required_wait()
            if wait > 0:
                logging.warning("Rate limit reached, sleeping %ss", wait)
                time.sleep(wait)
            continue

        return resp



def github_graphql(
    query: str,
    variables: dict | None = None,
    retries: int = 3,
    *,
    tm: TokenManager | None = None,
) -> dict:
    """POST a GraphQL query, with the same token rotation and backoff as github_get.

    Added for 2_extraction's discussions mining -- GitHub exposes discussions
    through GraphQL only, there is no REST endpoint for them. Returns the parsed
    JSON body, or {} if the request never succeeded (callers treat that as "no
    data", never as an error to propagate: one repo's discussions failing must
    not abort a multi-thousand-repo mining run).
    """
    tm = tm or token_manager
    retries = max(1, retries)
    rotation_budget = max(retries, tm.token_count() + 1)
    delay = 1

    for attempt in range(rotation_budget):
        wait = tm.required_wait() if tm.get() is None else 0
        if wait > 0:
            logging.info("[quota] all %d tokens used their GitHub quota -- pausing %ss (normal: code search allows ~10 queries/min per token)", tm.token_count(), wait)
            time.sleep(wait)

        headers = {**tm.headers(), "Content-Type": "application/json"}
        payload: dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = variables

        try:
            resp = session.post(
                f"{GITHUB_API}/graphql", headers=headers, json=payload, timeout=REQUEST_TIMEOUT
            )
        except requests.RequestException as exc:
            logging.warning("GraphQL request failed: %s", exc)
            if attempt < rotation_budget - 1:
                time.sleep(delay)
                delay *= 2
                continue
            return {}

        tm.update_rate_limit(resp.headers)

        if resp.status_code == 401 and attempt < rotation_budget - 1:
            logging.warning("401 for one token on GraphQL, rotating")
            continue

        if resp.status_code == 403:
            retry_after = resp.headers.get("Retry-After")
            if retry_after and attempt < rotation_budget - 1:
                sleep_for = int(retry_after) + 1
                logging.warning("GraphQL abuse detection, sleeping %ss", sleep_for)
                time.sleep(sleep_for)
                continue
            wait = tm.required_wait()
            if wait > 0 and attempt < rotation_budget - 1:
                logging.warning("GraphQL rate limit reached, sleeping %ss", wait)
                time.sleep(wait)
                continue

        if resp.status_code in (408, 422, 429) or resp.status_code >= 500:
            if attempt < rotation_budget - 1:
                logging.warning("Retryable GraphQL error %s, retrying in %ss", resp.status_code, delay)
                time.sleep(delay)
                delay *= 2
                continue

        if resp.status_code != 200:
            return {}
        try:
            return resp.json()
        except ValueError:
            return {}

    return {}


# Defensive client-side pacing for /search/code. GitHub's documented search
# limit is ~30 req/min PER TOKEN, but empirically (this session) 5 tokens
# rotating with zero pacing exhausted after ~45 rapid-fire calls, well under
# 5x30 -- consistent with the search bucket being scoped per AUTHENTICATED
# USER rather than per token when multiple tokens belong to the same account,
# so rotation may not multiply the budget the way it does for ordinary REST
# calls. Pacing to <1 req/sec keeps this safely under 30/min even in the
# worst case where all 5 tokens share one bucket.
_MIN_SEARCH_INTERVAL = 1.2
_last_search_call = 0.0


def search_code(query: str, page: int = 1) -> dict:
    """Execute one GitHub code-search query. Returns the full JSON response."""
    global _last_search_call
    elapsed = time.time() - _last_search_call
    if elapsed < _MIN_SEARCH_INTERVAL:
        time.sleep(_MIN_SEARCH_INTERVAL - elapsed)
    _last_search_call = time.time()

    params = {"q": query, "per_page": PER_PAGE, "page": page}
    resp = github_get(CODE_SEARCH_API, params=params, tm=search_token_manager)
    if resp.status_code != 200:
        logging.error("Code search error for %r: %s %s", query, resp.status_code, resp.text[:300])
        resp.raise_for_status()
    return resp.json()


def get_repo(full_name: str) -> dict | None:
    """GET /repos/{full_name}. Returns the JSON body, or None if not 200."""
    resp = github_get(f"{GITHUB_API}/repos/{full_name}")
    if resp.status_code != 200:
        return None
    return resp.json()


def get_contents(full_name: str, path: str) -> dict | None:
    """GET /repos/{full_name}/contents/{path}. Returns the JSON body, or None if not 200."""
    resp = github_get(f"{GITHUB_API}/repos/{full_name}/contents/{path}")
    if resp.status_code != 200:
        return None
    return resp.json()


def get_file_text(full_name: str, path: str) -> str | None:
    """Return the decoded text content of a file, or None if it doesn't exist / isn't a file."""
    data = get_contents(full_name, path)
    if not isinstance(data, dict) or data.get("type") != "file":
        return None
    encoding = data.get("encoding")
    content = data.get("content", "")
    if encoding == "base64":
        try:
            return base64.b64decode(content).decode("utf-8", errors="replace")
        except Exception:
            return None
    return content


def path_exists(full_name: str, path: str) -> bool:
    """Cheap existence check for a path in a repo (1 API call)."""
    return get_contents(full_name, path) is not None
