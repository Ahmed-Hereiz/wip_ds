"""Tiny JSON read/write helpers, shared by every stage."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


def save_json(data: Any, filepath: str | Path, indent: int = 2) -> None:
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=indent)


def atomic_save_json(data: Any, filepath: str | Path) -> None:
    """Write *data* to *filepath* via a temp file + rename, so a kill/crash
    mid-write can never leave a truncated/corrupted file (confirmed: a plain
    save_json() write got caught mid-write once and left invalid JSON --
    os.replace() is atomic on POSIX, this can't happen with it). Compact (no
    indent) -- meant for files rewritten often at scale, not for
    human-inspected output.

    The temp file name carries the pid and thread id. It used to be a fixed
    `<name>.tmp`, which was fine while every writer was single-threaded but
    stops being atomic the moment two of them overlap: both open the SAME temp
    path, their writes interleave into one file, and then both rename it over
    the target. The result is a syntactically broken registry that only shows
    up on the next run, as a parse failure that silently resets it to empty.
    """
    path = Path(filepath)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp_path, path)
    except BaseException:
        # Never leave a stray temp file behind on failure or interrupt.
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def read_json(filepath: str | Path) -> Any:
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)
