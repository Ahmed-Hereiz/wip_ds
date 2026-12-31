"""Live multi-ecosystem status dashboard for collect.py, backed by `rich`.

One pinned row per ecosystem (spinner, name, current stage, progress bar,
count, elapsed time) stays fixed at the bottom of the terminal while ordinary
log lines scroll above it -- so "which ecosystem is doing what right now" is
always visible at a glance instead of scrolling past in the log stream.

Progressive enhancement, not a hard dependency: if `rich` isn't installed in
whichever environment actually runs this script, every method here becomes a
no-op and common/logging_setup.py's plain ANSI single-line progress bars take
over instead -- nothing breaks, you just don't get the pinned table.

    pip install rich    # optional, unlocks this

Only collect.py (the multi-ecosystem orchestrator) uses this for real -- a
single collect_<name>.py run has only one ecosystem, so the plain
single-line progress bar from logging_setup.py is already the right amount
of UI for it and stays the default there.
"""

from __future__ import annotations

import logging

try:
    from rich.console import Console
    from rich.logging import RichHandler
    from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


_active: "Dashboard | None" = None


class Dashboard:
    """One pinned status row per ecosystem. Use as a context manager."""

    def __init__(self, ecosystems: list[str]):
        self.enabled = RICH_AVAILABLE
        self._task_ids: dict[str, int] = {}
        self.console = None
        self.progress = None
        if not self.enabled:
            return

        self.console = Console()
        self.progress = Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.fields[ecosystem]:<16}"),
            TextColumn("[white]{task.fields[stage]:<28}"),
            BarColumn(bar_width=28),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            console=self.console,
            transient=False,
        )
        for name in ecosystems:
            task_id = self.progress.add_task("", total=1, ecosystem=name, stage="queued", start=False)
            self._task_ids[name] = task_id

    def __enter__(self) -> "Dashboard":
        global _active
        if self.enabled:
            self.progress.start()
        _active = self
        return self

    def __exit__(self, *exc) -> None:
        global _active
        if self.enabled:
            self.progress.stop()
        _active = None

    def rich_console_handler(self) -> "logging.Handler | None":
        if not self.enabled:
            return None
        handler = RichHandler(console=self.console, show_path=False, markup=False, rich_tracebacks=False)
        # RichHandler renders its own time/level columns, so the record
        # itself should format down to just the message -- otherwise
        # logging.basicConfig() silently fills in BASIC_FORMAT
        # ("%(levelname)s:%(name)s:%(message)s") for any handler in its
        # `handlers=` list that has no formatter of its own, doubling up
        # with RichHandler's own level column (confirmed: reproduces even
        # in a 3-line stdlib+rich example, not specific to this codebase).
        handler.setFormatter(logging.Formatter("%(message)s"))
        return handler

    # -- internal, instance-level updates (called through the module-level
    #    helpers below so every other file can call dashboard.update(...)
    #    without checking "is a dashboard even active" every time) --------

    def _set_stage(self, ecosystem: str, stage: str) -> None:
        if not self.enabled or ecosystem not in self._task_ids:
            return
        task_id = self._task_ids[ecosystem]
        self.progress.start_task(task_id)
        self.progress.update(task_id, stage=stage)

    def _update(self, ecosystem: str, done: int, total: int) -> None:
        if not self.enabled or ecosystem not in self._task_ids:
            return
        self.progress.update(self._task_ids[ecosystem], completed=done, total=max(total, 1))

    def _finish(self, ecosystem: str, stage: str) -> None:
        if not self.enabled or ecosystem not in self._task_ids:
            return
        task_id = self._task_ids[ecosystem]
        task = self.progress.tasks[task_id]
        self.progress.update(task_id, stage=stage, completed=task.total or 1)
        self.progress.stop_task(task_id)


# --------------------------------------------------------------------------
# Module-level helpers: every caller uses these, never touches Dashboard
# directly, so they work identically whether a dashboard is active (routes
# to the pinned row), inactive (no-op, plain logging_setup bars take over),
# or rich isn't installed at all (no-op, same fallback).
# --------------------------------------------------------------------------


def get_active() -> "Dashboard | None":
    return _active


def is_active() -> bool:
    return _active is not None and _active.enabled


def set_stage(ecosystem: str, stage: str) -> None:
    if _active is not None:
        _active._set_stage(ecosystem, stage)


def update(ecosystem: str, done: int, total: int) -> None:
    if _active is not None:
        _active._update(ecosystem, done, total)


def finish(ecosystem: str, stage: str = "done") -> None:
    if _active is not None:
        _active._finish(ecosystem, stage)


def fail(ecosystem: str) -> None:
    finish(ecosystem, stage="failed")
