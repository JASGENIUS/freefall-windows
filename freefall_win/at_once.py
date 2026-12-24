"""Requests that need no model: "open Notes", "press enter", "scroll down". The brain runs those itself, through the
same safety check as every other step, so they are done in the time a model needs to start thinking.

Which sentences count is upstream's to say (freefall/instant.py). Everything else goes to the planner.
"""

from __future__ import annotations

import re
from typing import Any

from freefall import instant

from . import mac_open
from .words import IS_MAC

NOTE = "instant: "  # how the brain's note about such a request starts
OPENED = re.compile(r'open "(.+)" \(')
_match = instant.match


def match(text: str, **more: Any) -> instant.Intent | None:
    """Upstream's, but it only opens what is on this Mac. "Open YouTube" is not, and Windows has no such command: both
    are for a model."""
    intent = _match(text, **more)
    if intent is None or intent.kind != "open":
        return intent
    return intent if IS_MAC and mac_open.find(intent.text) else None


def register() -> None:
    """In the brain's process."""
    instant.match = match


def needs_no_model(text: str, *, one_display: bool) -> bool:
    """Whether to give this to the brain although Claude Code plans. A picture of several displays has a middle that
    may be on none of them, so there Claude Code says what to scroll."""
    system = "macos" if IS_MAC else "windows"
    intent = match(text, last_scroll=None, now=0.0, platform=system, app=None)
    return intent is not None and intent.kind in (("open", "press", "scroll") if one_display else ("open", "press"))


def answer(note: str) -> str:
    """The brain's note about what it did, for the user."""
    if not note.startswith(NOTE):
        return note
    opened = OPENED.search(note)
    return f"Opened {opened[1]}." if opened else "Done."
