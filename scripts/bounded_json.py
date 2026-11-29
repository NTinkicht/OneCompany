"""Shared bounded JSON evidence reader (OC-P1-01/04 audit slice, #653).

Reads one regular file without following a symlink or blocking on a FIFO/device, caps its size,
and refuses duplicate keys at any depth. Raises ValueError with a specific reason; never a traceback.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

MAX_BYTES = 1024 * 1024


def reject_duplicate_keys(pairs):
    """json keeps the last repeated key, which could hide a finding or a revision; refuse it."""
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate key")
    return dict(pairs)


def read_json(path: Path, max_bytes: int = MAX_BYTES) -> object:
    if not hasattr(os, "O_NOFOLLOW"):
        raise ValueError("secure read unavailable on this platform")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        if Path(path).is_symlink():
            raise ValueError("symlink refused") from None
        raise ValueError("file unreadable") from None
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("regular file required")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            raw = stream.read(max_bytes + 1)
    except OSError:
        # A read-time I/O error (e.g. EIO) must surface as the same unreadable-evidence ValueError.
        raise ValueError("file unreadable") from None
    finally:
        os.close(descriptor)
    if len(raw) > max_bytes:
        raise ValueError("file too large")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
    except (UnicodeError, ValueError):
        raise ValueError("not valid JSON or duplicate key") from None
