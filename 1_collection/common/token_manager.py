"""Cycle through multiple GitHub tokens.

Ported from ../../plugins/wip-software_for_agents/1_collection/token_manager.py
with one change: status lines go through logging.debug instead of print(), so
they land in the per-collector log file instead of spamming stdout.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Dict, Iterable, List, Mapping, Tuple

from common.config import load_github_tokens


class TokenManager:
    """Round-robin GitHub tokens, tracking each one's rate-limit state.

    - Tokens are de-duplicated while preserving order.
    - Rate-limit headers are parsed case-insensitively.
    - ``required_wait()`` logs a masked per-token status line for debugging.

    THREAD SAFETY. Every method touching shared state takes ``_lock``, because
    the metrics phase now fetches repositories from a thread pool.

    The subtle hazard is ``_last``, not the counters. The original flow was
    ``headers()`` (which sets ``_last``) followed by
    ``update_rate_limit(resp.headers)`` (which reads it). With two threads in
    flight that interleaves as:

        thread A  headers()            -> _last = tokenA
        thread B  headers()            -> _last = tokenB
        thread A  update_rate_limit()  -> writes tokenA's counters onto tokenB

    Nothing raises; the accounting just goes quietly wrong, and the first
    symptom is unexplained 403s once a token is believed to hold quota it does
    not have. ``acquire()`` closes this by returning the token alongside the
    headers, so the caller names it explicitly when reporting the response.
    ``_last`` remains only as a fallback for callers that never adopted it.
    """

    def __init__(self, tokens: Iterable[str] | None = None) -> None:
        raw_tokens = list(tokens) if tokens is not None else load_github_tokens()

        seen = set()
        self._tokens: List[str] = []
        for t in raw_tokens:
            if t and t not in seen:
                seen.add(t)
                self._tokens.append(t)

        self._index = 0
        self._last: str | None = None
        self._lock = threading.Lock()
        now = int(time.time())
        # remaining=1 so every token gets tried once before we know its true limit.
        self._info: Dict[str, Dict[str, int]] = {t: {"remaining": 1, "reset": now} for t in self._tokens}

    def _mask(self, token: str | None) -> str:
        if token is None:
            return "None"
        if len(token) <= 8:
            return f"{token[:2]}…{token[-2:]}"
        return f"{token[:4]}…{token[-4:]}"

    def _get_locked(self) -> str | None:
        """Pick the next usable token. Caller must hold ``_lock``."""
        if not self._tokens:
            return None

        now = int(time.time())
        n = len(self._tokens)
        for _ in range(n):
            token = self._tokens[self._index]
            self._index = (self._index + 1) % n

            info = self._info.setdefault(token, {"remaining": 1, "reset": now})
            remaining = int(info.get("remaining", 1))
            reset = int(info.get("reset", now))

            if remaining > 0 or reset <= now:
                self._last = token
                return token

        self._last = None
        return None

    def get(self) -> str | None:
        """Return the next usable token, or None if none are available."""
        with self._lock:
            return self._get_locked()

    def acquire(self) -> Tuple[dict[str, str], str | None]:
        """Return ``(headers, token)`` for the next usable token.

        Preferred over ``headers()`` under concurrency: the caller keeps the
        token and passes it back to ``update_rate_limit(..., token=tok)``, so
        the response is credited to the token that actually made the request
        rather than to whichever one ``_last`` happens to hold by then.
        """
        with self._lock:
            token = self._get_locked()
        logging.debug("using token %s", self._mask(token))
        headers = (
            {"Authorization": f"token {token}", "X-GitHub-Api-Version": "2022-11-28"}
            if token
            else {}
        )
        return headers, token

    def headers(self) -> dict[str, str]:
        """Return Authorization headers for the next token (advances the pointer).

        Retained for single-threaded callers. Concurrent code should use
        ``acquire()`` so the token can be named when reporting the response.
        """
        return self.acquire()[0]

    def update_rate_limit(self, headers: Mapping[str, str], token: str | None = None) -> None:
        """Update counters for *token* from GitHub response *headers*."""
        lower = {str(k).lower(): str(v) for k, v in headers.items()}
        rem_val = lower.get("x-ratelimit-remaining")
        reset_val = lower.get("x-ratelimit-reset")

        with self._lock:
            tok = token or self._last
            if not tok or tok not in self._info:
                return
            if rem_val is not None:
                try:
                    self._info[tok]["remaining"] = int(rem_val)
                except (TypeError, ValueError):
                    pass
            if reset_val is not None:
                try:
                    self._info[tok]["reset"] = int(reset_val)
                except (TypeError, ValueError):
                    pass
            remaining, reset = self._info[tok]["remaining"], self._info[tok]["reset"]
        logging.debug("token %s remaining=%s reset=%s", self._mask(tok), remaining, reset)

    def required_wait(self) -> int:
        """Seconds to wait until any exhausted token resets (0 if one is ready now)."""
        now = int(time.time())
        with self._lock:
            snapshot = [(t, dict(info)) for t, info in self._info.items()]
        waits: List[int] = []
        for t, info in snapshot:
            remaining = int(info.get("remaining", 1))
            reset = int(info.get("reset", now))
            reset_in = max(reset - now, 0)
            logging.debug("token=%s remaining=%s reset_in=%ss", self._mask(t), remaining, reset_in)
            waits.append(reset_in + 1)
        return min(waits) if waits else 0

    def token_count(self) -> int:
        return len(self._tokens)
