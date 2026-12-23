"""What the session tells the interface. Plain immutable data, no Qt."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

CONNECTED = "connected"  # text: the planner the brain reports
CLOSED = "closed"  # text: why the session ended
LABEL = "label"  # text: Listening, Thinking, Working, Paused, Waiting for you, Idle
SAY = "say"  # text: an answer for the user
TASK = "task"  # text: title; data: state, notes
COMMAND = "command"  # text: the line; data: ok, error, dry_run
CONFIRM = "confirm"  # text: summary; data: confirm_id, countdown_s
BLOCKED = "blocked"  # text: why the safety gate refused a line
ERROR = "error"  # text: message; data: code
STOPPED = "stopped"  # text: why input stopped (Esc twice, you took over)
PAUSED = "paused"  # text: the user is using the computer, so the task waits for them
RESUMED = "resumed"  # they have stopped: the task carries on
TAKEN_IN = "taken_in"  # data: number. The planner has read something said while it worked
DECIDED = "decided"  # text: now, next or drop; data: number. What it made of it
ENGINE = "engine"  # text: progress from an outside planner (Claude Code); data: lines, when it is about to act
POINTER = "pointer"  # data: x, y (desktop pixels) where the next step points
CAPTURE_BACK = "capture_back"  # the screen can be captured again after an error with code "capture"


@dataclass(frozen=True)
class UiEvent:
    kind: str
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)


EventSink = Callable[[UiEvent], None]
