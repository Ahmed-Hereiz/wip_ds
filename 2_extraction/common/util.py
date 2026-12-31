"""Shared plumbing for the four extraction stages: paths, config, logging,
progress display, HTTP with retries, CSV writing, and a YAML loader that
accepts DSH's `!!js` values.

Nothing else in 2_extraction may hardcode a path.
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]          # .../dsh-plugin/2_extraction
PROJECT = HERE.parent                               # .../dsh-plugin
OUT = HERE / "out"                                  # per-stage caches and resume state
LOGS = HERE / "logs"
DATA = PROJECT / "data"                             # the four result CSVs

sys.path.insert(0, str(HERE / "vendor"))            # PyYAML is vendored (the image has none)
import yaml  # noqa: E402

for _d in (OUT, LOGS, DATA):
    _d.mkdir(parents=True, exist_ok=True)

STAGES = {1: "bundles", 2: "profiles", 3: "npm", 4: "clones"}
OFFICIAL_SCOPE = "@deepseek-ai/"
OFFICIAL_REPO = "deepseek-ai/deepseek-harness"

# ------------------------------------------------------------------ config --
DEFAULT_CONFIG = {
    # where 1_collection wrote its output; on sail that is ../1_collection/output
    "collection_output": str(PROJECT / "1_collection" / "output"),
    "star_threshold": 10,          # clones: repos with MORE than this many stars
    "clone_root": str(Path.home() / "dsh_clones"),
    "clone_stage_dir": "/tmp/dsh_clone_stage",
    "clone_workers": 4,
    "fetch_workers": 16,           # raw.githubusercontent / npm registry
    "git_timeout": 1800,
}


def load_config() -> dict:
    """extraction.config.json overrides the defaults; DSH_EXTRACT_<KEY> env vars override both."""
    cfg = dict(DEFAULT_CONFIG)
    path = HERE / "extraction.config.json"
    if path.exists():
        cfg.update(json.loads(path.read_text()))
    for k in cfg:
        v = os.getenv(f"DSH_EXTRACT_{k.upper()}")
        if v is not None:
            cfg[k] = type(DEFAULT_CONFIG[k])(v)
    return cfg


def collection_file(cfg: dict, *candidates: str) -> Path:
    """First existing collection output among candidates (relative to collection_output),
    falling back to ../1_collection/output_sail/<basename> -- the local copy of the sail run."""
    base = Path(cfg["collection_output"])
    tried = []
    for c in candidates:
        for p in (base / c, PROJECT / "1_collection" / "output_sail" / Path(c).name):
            tried.append(p)
            if p.exists():
                return p
    raise FileNotFoundError("collection output not found; tried:\n  " + "\n  ".join(map(str, tried)))


# ----------------------------------------------------------------- logging --
def setup_logging(name: str) -> Path:
    log = LOGS / f"{name}.log"
    fmt = logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S")
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    for h in (logging.StreamHandler(sys.stdout), logging.FileHandler(log, encoding="utf-8")):
        h.setFormatter(fmt)
        root.addHandler(h)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    return log


def banner(n: int, title: str, inputs: list | None = None, output: Path | None = None) -> None:
    logging.info("=" * 78)
    logging.info("STAGE %d/4  %s", n, title)
    for i in inputs or []:
        logging.info("  in : %s", i)
    if output:
        logging.info("  out: %s", output)
    logging.info("=" * 78)


def fmt_secs(s: float) -> str:
    s = int(max(s, 0))
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s"


class Progress:
    """One status line at most every `every` seconds (and on the first and last item):

        [2/4 profiles]  120/480 (25.0%) | ok 110 | no patch 10 | 18.2/s | 0m19s left | now: owner/repo
    """

    def __init__(self, stage: int, total: int, every: float = 5.0):
        self.tag = f"[{stage}/4 {STAGES[stage]}]"
        self.total, self.every = total, every
        self.done, self.counts = 0, {}
        self.t0 = self.last = time.monotonic()
        self.lock = threading.Lock()

    def step(self, outcome: str, now: str = "") -> None:
        with self.lock:
            self.done += 1
            self.counts[outcome] = self.counts.get(outcome, 0) + 1
            t = time.monotonic()
            if self.done in (1, self.total) or t - self.last >= self.every:
                self.last = t
                self._print(t, now)

    def _print(self, t: float, now: str) -> None:
        el = t - self.t0
        rate = self.done / el if el else 0.0
        left = (self.total - self.done) / rate if rate else 0.0
        parts = " | ".join(f"{k} {v:,}" for k, v in sorted(self.counts.items(), key=lambda kv: -kv[1]))
        logging.info("%s %s/%s (%4.1f%%) | %s | %.1f/s | %s left%s", self.tag, f"{self.done:,}", f"{self.total:,}",
                     100 * self.done / max(self.total, 1), parts, rate, fmt_secs(left), f" | now: {now}" if now else "")

    def finish(self) -> None:
        logging.info("%s finished %s items in %s: %s", self.tag, f"{self.done:,}", fmt_secs(time.monotonic() - self.t0),
                     ", ".join(f"{k} {v:,}" for k, v in sorted(self.counts.items(), key=lambda kv: -kv[1])))


# -------------------------------------------------------------------- http --
_session = None


def http_get(url: str, *, timeout: int = 30, tries: int = 5, headers: dict | None = None):
    """GET with retries on network errors, 429 and 5xx. Returns (status, text); status 0 = gave up."""
    global _session
    import requests
    if _session is None:
        _session = requests.Session()
        _session.headers["User-Agent"] = "dsh-plugin-study (research; Queen's University)"
        adapter = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=64)  # >= fetch_workers
        _session.mount("https://", adapter)
    delay = 2.0
    for attempt in range(1, tries + 1):
        try:
            r = _session.get(url, timeout=timeout, headers=headers)
        except requests.RequestException as e:
            if attempt == tries:
                logging.warning("[http] giving up on %s: %s", url, type(e).__name__)
                return 0, ""
        else:
            if r.status_code == 429 or r.status_code >= 500:
                wait = float(r.headers.get("Retry-After") or delay)
                if attempt == tries:
                    return r.status_code, ""
                time.sleep(min(wait, 60))
            else:
                return r.status_code, r.text
        time.sleep(delay)
        delay = min(delay * 2, 60)
    return 0, ""


def raw_url(html_url: str) -> str:
    """github.com/<o>/<r>/blob/<sha>/<path> -> raw.githubusercontent.com/<o>/<r>/<sha>/<path> (no API quota)."""
    return html_url.replace("https://github.com/", "https://raw.githubusercontent.com/").replace("/blob/", "/", 1)


def blob_sha(html_url: str) -> str:
    return html_url.split("/blob/", 1)[1].split("/", 1)[0]


# --------------------------------------------------------------------- yaml --
class JsExpr(str):
    """A `!!js` value: the expression text, kept as a string so it can be inspected."""


class _TolerantLoader(yaml.SafeLoader):
    pass


def _construct_any(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
        return JsExpr(value) if suffix.endswith("js") else value
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_mapping(node, deep=True)


_TolerantLoader.add_multi_constructor("tag:yaml.org,2002:", _construct_any)
_TolerantLoader.add_multi_constructor("!", _construct_any)


def load_patch(text: str):
    """Parse a DSH patch file; custom tags (`!!js`, `!text`, ...) never fail the parse."""
    return yaml.load(text, Loader=_TolerantLoader)


# ---------------------------------------------------------------- jsonl/csv --
def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass  # a line cut by a kill mid-write; it is simply redone
    return out


class JsonlAppender:
    """Thread-safe append-only resume log."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(path, "a", encoding="utf-8")
        self.lock = threading.Lock()

    def write(self, obj: dict) -> None:
        with self.lock:
            self.f.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self.f.flush()

    def close(self) -> None:
        self.f.close()


def write_csv(path: Path, cols: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore", quoting=csv.QUOTE_MINIMAL)
        w.writeheader()
        for r in rows:
            w.writerow({k: ("|".join(map(str, v)) if isinstance(v, (list, tuple, set)) else v) for k, v in r.items()})
    tmp.replace(path)
    logging.info("wrote %s (%s rows, %d columns)", path, f"{len(rows):,}", len(cols))


def data_path(name: str, sample: bool) -> Path:
    """data/<name>.csv for a full run; data/_sample/<name>.csv for a --limit test run."""
    return (DATA / "_sample" if sample else DATA) / f"{name}.csv"


# ------------------------------------------------------------------- misc --
_GH = re.compile(r"github\.com[/:]([^/\s]+)/([^/\s#?]+?)(?:\.git)?(?:[/#?].*)?$", re.I)


def github_repo(url) -> str:
    """owner/repo from any repository-ish value (string, {url}, git+https, github:owner/repo)."""
    if isinstance(url, dict):
        url = url.get("url", "")
    if not isinstance(url, str) or not url:
        return ""
    u = url.strip()
    if u.startswith("github:"):
        u = "github.com/" + u[len("github:"):]
    elif re.fullmatch(r"[\w.-]+/[\w.-]+", u):  # npm shorthand owner/repo
        u = "github.com/" + u
    m = _GH.search(u)
    return f"{m.group(1)}/{m.group(2)}".lower() if m else ""


def range_kind(spec) -> str:
    """How a dependency range is written: exact / caret / tilde / any / range / workspace / link / file / git / other."""
    if not isinstance(spec, str):
        return "other"
    s = spec.strip()
    if s in ("", "*", "latest", "x"):
        return "any"
    for p, k in (("workspace:", "workspace"), ("link:", "link"), ("file:", "file"), ("npm:", "alias"),
                 ("github:", "git"), ("git+", "git"), ("git:", "git"), ("http", "url")):
        if s.startswith(p):
            return k
    if s.startswith("^"):
        return "caret"
    if s.startswith("~"):
        return "tilde"
    if re.fullmatch(r"v?\d+\.\d+\.\d+(-[\w.]+)?(\+[\w.]+)?", s):
        return "exact"
    return "range"
