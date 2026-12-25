"""What Freefall says about a task: on the card, in its questions and in the log. No Qt."""

from __future__ import annotations

import html
from dataclasses import dataclass

from . import api_keys, events, settings
from .api_providers import API_PROVIDERS
from .events import UiEvent
from .words import IS_MAC, KEY_STORE, VARIABLE

LOGGED_CHARS = 200
# Events whose text is our own or the brain's fixed wording. The text of the
# others can hold what the user said, what is on the screen or what gets typed,
# and that stays out of the log.
LOGGED_TEXT = frozenset(
    {events.CONNECTED, events.CLOSED, events.LABEL, events.ERROR, events.STOPPED, events.PAUSED, events.DECIDED}
)
LOGGED_REASON_CHARS = 80
QUOTES_THE_USER = "instant"  # the code of an error whose text starts with what the user asked for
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
    if event.data.get("code") == QUOTES_THE_USER:
        return f"{event.kind} [{QUOTES_THE_USER}] ({len(event.text)} chars)"
    if event.kind in LOGGED_TEXT:
        reason = str(event.data.get("reason") or "")[:LOGGED_REASON_CHARS]  # an error from Windows, not user text
        return f"{event.kind} {event.text[:LOGGED_CHARS]}{f' [{reason}]' if reason else ''}".replace("\n", " ")
    verb = f" {event.text.split(' ', 1)[0][:12]}" if event.kind == events.COMMAND and event.text else ""
    return f"{event.kind}{verb} ({len(event.text)} chars)"


def recipient_question(planner: str) -> str:
    terms = f"\n\n{API_PROVIDERS[planner].terms}" if planner in API_PROVIDERS else ""
    return (
        f"With {settings.PLANNER_NAMES[planner]}, Freefall sends pictures of your screen and your request to "
        f"{settings.PLANNER_RECIPIENTS[planner]}.{terms}\n\nNothing is sent until you make a request. Go ahead?"
    )


def key_question(name: str, source: str) -> str:
    """What is asked for an API key, and what happens to it. HTML."""
    provider = API_PROVIDERS[name]
    now = {
        api_keys.SAVED: "A key is saved. Paste a new one to replace it, or leave this empty to remove it.",
        api_keys.FROM_SYSTEM: f"Freefall can already use the key in the {VARIABLE} {provider.key_env}. "
        "A key you paste here is used instead.",
    }.get(source, "Paste your key.")
    kept = f"It is kept in {KEY_STORE}{'' if IS_MAC else ' on this PC'}."
    link = f'<a href="{html.escape(provider.key_page)}">{html.escape(provider.key_page)}</a>'
    return f"<p>{html.escape(provider.terms)}</p><p>Get a key: {link}</p><p>{html.escape(f'{now} {kept}')}</p>"
