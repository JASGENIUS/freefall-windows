"""Who can change a program on a Mac. trust_win.py is the same for Windows."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = 0
OTHERS_WRITE, GROUP_WRITES = 0o002, 0o020
# Whoever is in these can already do anything here. Homebrew lets the second one write to its folder.
WHEEL, ADMIN = 0, 80


def available() -> bool:
    return hasattr(os, "getuid")


def safe_owner(path: Path, *, allow_capabilities: bool = False) -> bool:
    """Whether only this user or an administrator can change this file or folder. Upstream's own rule for Codex."""
    try:
        found = path.stat()
    except OSError:
        return False
    if found.st_uid not in (ROOT, os.getuid()) or found.st_mode & OTHERS_WRITE:
        return False
    return not found.st_mode & GROUP_WRITES or found.st_gid in (WHEEL, ADMIN)
