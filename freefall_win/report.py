"""What Freefall says about a task: on the card, in its questions and in the log. No Qt."""

from __future__ import annotations

from dataclasses import dataclass

from . import events, settings
from .events import UiEvent

LOGGED_CHARS = 200
# Events whose text is our own or the brain's fixed wording. The text of the
# others can hold what the user said, what is on the screen or what gets typed,
# and that stays out of the log.
LOGGED_TEXT = frozenset(
    {events.CONNECTED, events.CLOSED, events.LABEL, events.ERROR, events.STOPPED, events.PAUSED, events.DECIDED}
)
LOGGED_REASON_CHARS = 80
PLANNED_ONLY = "Watch mode: nothing was clicked or typed. Switch to Act on the prompt bar to have it done."
CONFIRMATIONS_QUESTION = (
    "Freefall will stop asking before steps it finds risky, such as pressing Enter where that could send "
    "something, or typing where it cannot tell what the field is.\n\n"
    "It still asks before closing an app or a window, it still refuses what it never allows, and Esc twice "
    "still stops it.\n\nStop asking?"
)
DRIVE_QUESTION = (
    "In Act mode Freefall moves your mouse and types on your keyboard for real, in whatever app is in front.\n\n"
    "It asks before steps that look like sending, deleting or paying, and pressing Esc twice stops it at once. "
    "It can still make mistakes.\n\nTurn Act mode on?"
)


@dataclass(frozen=True)
class Outcome:
    label: str
    text: str
    tone: str


def outcome(answer: str, problem: str, stopped: bool, planned_only: bool = False) -> Outcome:
    """What the card says when a task ends."""
    if stopped:
        return Outcome("Stopped", problem or answer, "idle")
    if problem:
        return Outcome("Problem", problem, "error")
    if planned_only:
        return Outcome("Planned only", f"{PLANNED_ONLY}\n\n{answer}".strip(), "idle")
    return Outcome("Done", answer, "done")


def log_line(event: UiEvent) -> str:
    """What the log keeps of an event: its kind, and its text only when that cannot be private."""
    if event.kind in LOGGED_TEXT:
        reason = str(event.data.get("reason") or "")[:LOGGED_REASON_CHARS]  # an error from Windows, not user text
        return f"{event.kind} {event.text[:LOGGED_CHARS]}{f' [{reason}]' if reason else ''}".replace("\n", " ")
    verb = f" {event.text.split(' ', 1)[0][:12]}" if event.kind == events.COMMAND and event.text else ""
    return f"{event.kind}{verb} ({len(event.text)} chars)"


def recipient_question(planner: str) -> str:
    return (
        f"With {settings.PLANNER_NAMES[planner]}, Freefall sends pictures of your screen and your request to "
        f"{settings.PLANNER_RECIPIENTS[planner]}.\n\nNothing is sent until you make a request. Go ahead?"
    )
