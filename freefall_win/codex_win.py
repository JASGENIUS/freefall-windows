"""Lets upstream's ChatGPT planner run the Codex CLI on Windows.

Upstream only starts a Codex program that nobody but the user or the system
could have replaced, and it can only check that on macOS and Linux, so on
Windows it refuses. This gives it a Windows check that is as strict, and tells
it where Codex lives. Upstream's own files stay as they are: `apply` puts these
functions in place of its own, inside the brain process only (brain.py).
"""

from __future__ import annotations

import os
from pathlib import Path
from types import ModuleType

from . import trust_win

PROGRAM = "codex.exe"
# Who signs the Codex CLI for Windows.
PUBLISHERS = frozenset({"OpenAI OpCo, LLC"})
NO_CHECK = (
    "Freefall could not find a trusted Codex CLI because Windows' file security could not be read "
    "(the pywin32 package is missing). Choose another planner."
)
# Where the profile and the system live. Without SystemRoot a program cannot open a network socket.
KEPT_VARIABLES = frozenset(
    {
        "USERPROFILE",
        "USERNAME",
        "HOMEDRIVE",
        "HOMEPATH",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "WINDIR",
        "TEMP",
        "TMP",
        "PATHEXT",
        "COMSPEC",
    }
)
_NEEDED = (
    "_ENV_KEEP",
    "_SYSTEM_PATH",
    "_candidate_dirs",
    "ownership_issue",
    "_safe_owner",
    "trusted_executable",
    "find_codex",
    "child_env",
)


def candidate_dirs(home: Path) -> list[str]:
    """Where codex.exe usually lives."""
    local = os.environ.get("LOCALAPPDATA") or str(home / "AppData" / "Local")
    return [
        os.path.join(local, "Programs", "OpenAI", "Codex", "bin"),
        str(home / ".cargo" / "bin"),
        str(home / ".bun" / "bin"),
        str(home / ".volta" / "bin"),
    ]


def system_path() -> list[str]:
    root = os.environ.get("SystemRoot") or r"C:\Windows"
    return [os.path.join(root, "System32"), root]


def ownership_issue() -> str | None:
    return None if trust_win.available() else NO_CHECK


def safe_owner(path: Path) -> bool:
    """Changeable only by this user or the system. Codex's own sandbox may write to its
    install folder too: trusted_executable then asks for OpenAI's signature."""
    return trust_win.safe_owner(path, allow_capabilities=True)


def trusted_executable(path: str | Path) -> str | None:
    """`path` when it is a codex program that nobody else can replace, else None.

    Only a real .exe: a .cmd shim goes through cmd.exe, whose quoting rules would let an
    argument run a second command. The signature is read once, here: a program swapped in
    after this check is not caught, nor is a DLL that Codex's own sandbox put next to it."""
    program = Path(path)
    if program.name.lower() == "codex":  # the name upstream looks for
        program = program.with_name(PROGRAM)
    if not program.is_absolute():
        return None
    try:
        real = program.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not real.is_file() or real.suffix.lower() != ".exe":
        return None
    places = {program.parent, real, real.parent}
    if not all(safe_owner(place) for place in places):
        return None
    if not all(trust_win.safe_owner(place) for place in places) and not trust_win.signed_by(real, PUBLISHERS):
        return None
    return str(program)


def apply(chatgpt: ModuleType) -> None:
    """Put the Windows checks into upstream's `freefall.providers.chatgpt`. Fails loudly when a
    newer upstream has moved something, so that a check is never quietly left out."""
    missing = [name for name in _NEEDED if not hasattr(chatgpt, name)]
    if missing:
        raise RuntimeError(f"This version of Freefall does not fit the Windows app: {', '.join(missing)} is gone.")
    chatgpt._ENV_KEEP = set(chatgpt._ENV_KEEP) | KEPT_VARIABLES
    chatgpt._SYSTEM_PATH = system_path()
    chatgpt._candidate_dirs = candidate_dirs
    chatgpt.ownership_issue = ownership_issue
    chatgpt._safe_owner = safe_owner
    chatgpt.trusted_executable = trusted_executable
