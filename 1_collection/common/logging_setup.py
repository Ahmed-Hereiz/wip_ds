"""Console + file logging, with color and an in-place (non-scrolling) progress bar.

Zero extra dependencies on purpose: colors are plain ANSI escape codes, not
`rich` -- this repo may be run by a different OS user than the one that
happens to have `rich` installed, and a colored terminal isn't worth an
ImportError at the worst possible moment (mid multi-hour run). Colors and the
in-place progress bar both auto-disable when stdout isn't a real terminal
(piped/redirected) or when NO_COLOR is set, falling back to plain scrolling
lines that stay readable either way.

The log FILE never contains ANSI codes (plain formatter), and never contains
the intermediate progress-bar frames (those are terminal-only, overwritten in
place) -- only a single summary line per stage, so `logs/*.log` stays a clean,
grep-able record instead of thousands of overwritten frames.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from common import dashboard
from common.config import LOG_DIR

_IS_TTY = sys.stdout.isatty()
_COLOR = _IS_TTY and os.environ.get("NO_COLOR") is None and os.environ.get("TERM") != "dumb"

_CODES = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "red": "\033[31m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "blue": "\033[34m",
    "magenta": "\033[35m",
    "cyan": "\033[36m",
    "bold_red": "\033[1;31m",
}


def _c(text: str, *styles: str) -> str:
    if not _COLOR:
        return text
    prefix = "".join(_CODES[s] for s in styles)
    return f"{prefix}{text}{_CODES['reset']}"


_LEVEL_STYLES = {
    logging.DEBUG: ("dim",),
    logging.INFO: ("cyan",),
    logging.WARNING: ("yellow",),
    logging.ERROR: ("bold_red",),
    logging.CRITICAL: ("bold_red",),
}


class _ColorFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        styles = _LEVEL_STYLES.get(record.levelno, ())
        if not styles or not _COLOR:
            return base
        # Color just the "LEVEL   " token, keep the timestamp dim and the
        # message body plain so numbers/paths stay easy to read.
        time_part, _, rest = base.partition(" ")
        level_token, _, message = rest.partition(" ")
        return f"{_c(time_part, 'dim')} {_c(level_token, *styles)} {message}"


def configure_logging(name: str, *, level: int = logging.INFO) -> Path:
    """(Re)configure root logging to write to logs/<name>.log AND the console."""
    log_path = LOG_DIR / f"{name}.log"

    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    fmt = "%(asctime)s %(levelname)-7s %(message)s"
    datefmt = "%H:%M:%S"

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(logging.Formatter(fmt, datefmt=datefmt))

    # When a Dashboard is active (collect.py's multi-ecosystem run), log
    # lines need to print THROUGH its rich Console so they scroll cleanly
    # above the pinned per-ecosystem status rows instead of corrupting them.
    # Otherwise, the plain ANSI-colored handler from this module.
    rich_handler = dashboard.get_active().rich_console_handler() if dashboard.is_active() else None
    if rich_handler is not None:
        console_handler = rich_handler
    else:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(_ColorFormatter(fmt, datefmt=datefmt))

    logging.basicConfig(level=level, handlers=[file_handler, console_handler], force=True)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    return log_path


def banner(title: str) -> None:
    line = "=" * 78
    if _COLOR:
        logging.info(_c(line, "cyan"))
        logging.info(_c(title, "bold", "cyan"))
        logging.info(_c(line, "cyan"))
    else:
        logging.info(line)
        logging.info(title)
        logging.info(line)


def progress_bar(done: int, total: int, width: int = 28) -> str:
    if total <= 0:
        filled = 0
    else:
        filled = min(width, int(width * done / total))
    bar = _c("#" * filled, "green") + _c("-" * (width - filled), "dim")
    return f"[{bar}]"


def log_progress(done: int, total: int, label: str = "") -> None:
    """Permanent, scrolling progress line -- goes to console AND the log file.

    Use this for milestones you want kept in the file (stage start/end,
    periodic checkpoints). For a smooth, non-scrolling live counter, use
    live_progress() instead.
    """
    pct = (100 * done / total) if total else 100.0
    suffix = f" | {label}" if label else ""
    logging.info("%s %d/%d (%5.1f%%)%s", progress_bar(done, total), done, total, pct, suffix)


def live_progress(
    done: int, total: int, label: str = "", *, final: bool = False, ecosystem: str | None = None
) -> None:
    """In-place progress line: overwrites itself on a TTY instead of scrolling.

    If a Dashboard is active (collect.py's multi-ecosystem run) and
    *ecosystem* is given, this routes straight to that ecosystem's pinned
    row instead of drawing its own line -- the dashboard already IS the
    live counter in that case, a second one would just fight it for the
    terminal. A single final summary line still goes to the log file either
    way, so the file stays a complete record regardless of which display
    mode was active on screen.

    Only the FINAL call for a given stage (final=True, or done>=total) leaves
    a permanent trace -- via a normal logging.info() call, so it lands in the
    log file too. Every intermediate frame is terminal-only and vanishes once
    overwritten, which is the point: a multi-thousand-item stage shouldn't
    dump one line per item into your scrollback or the log file.

    Falls back to plain scrolling logging.info() calls when stdout isn't a
    real terminal (piped output, redirected to a file, etc.), since carriage
    returns are meaningless there.
    """
    pct = (100 * done / total) if total else 100.0
    suffix = f" | {label}" if label else ""
    is_final = final or done >= total

    if ecosystem is not None and dashboard.is_active():
        dashboard.update(ecosystem, done, total)
        if is_final:
            logging.info("%s %d/%d (%5.1f%%)%s", progress_bar(done, total), done, total, pct, suffix)
        return

    if not _IS_TTY:
        # Without a terminal, keep the scrollback readable: about every 2%.
        if is_final or done == 1 or done % max(25, total // 50) == 0:
            logging.info("%s %d/%d (%5.1f%%)%s", progress_bar(done, total), done, total, pct, suffix)
        return

    line = f"{progress_bar(done, total)} {done}/{total} ({pct:5.1f}%){suffix}"
    # "\033[K" erases from the cursor to the end of the line -- robust against
    # a shorter line following a longer one, unlike padding by character
    # count (which ANSI color codes would throw off anyway, since they add
    # invisible characters to len()).
    sys.stdout.write("\r" + line + "\033[K")
    sys.stdout.flush()

    if is_final:
        sys.stdout.write("\n")
        sys.stdout.flush()
        # Plain (uncolored-bar-free duplicate) line into the persistent log,
        # via the normal handlers -- this is what ends up in the .log file.
        logging.info("%s %d/%d (%5.1f%%)%s", progress_bar(done, total), done, total, pct, suffix)
