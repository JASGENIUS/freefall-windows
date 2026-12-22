"""Freefall steps aside while the user is using the computer, then carries on.

Windows has one keyboard focus and one mouse button, so Freefall and the user
cannot both use them. A key press or a click of the user's pauses the task,
unless it was on one of Freefall's own windows, such as the Allow button.
Once they have left both alone for a moment, the planner is told to look again
and carry on from what is on screen now: steps planned before the pause are
thrown away, because the user may have changed what those steps were for.

Moving the mouse does not pause anything: Freefall only borrows the pointer for
the length of a click (pointer_loan).
"""

from __future__ import annotations

import time
from collections.abc import Callable

RESUME_AFTER_S = 1.5  # this long without a key press or click: the user is done
RECENT_S = 1.0  # a line that comes due this soon after one waits instead of running
HOLD_S = 25.0  # a line is answered this long after it came in: the brain gives up on it after 30 s
PAUSE_MAX_S = 120.0  # still busy after this: the user has taken over, and the task ends
POLL_S = 0.1
# No planner looks, thinks and answers faster than this. Steps that come sooner after the last ones were
# written together with those, before the planner knew how they went.
PLANNING_TAKES_S = 0.4

_LOOK = "Look at the screen again and carry on with the task from what is there now."
NOT_RUN = f"paused: the user was using the computer, so this line did not run, nor did any after it. {_LOOK}"
# The user stepped in while the line was running, perhaps right at its end.
CUT_SHORT = (
    "paused: the user started using the computer during this line. It may have run in full, in part or not at "
    f"all; the lines after it did not run. {_LOOK} Do not repeat what already happened."
)


class Pause:
    """When the user last used the computer, and whether the task is waiting for them."""

    def __init__(self, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._used_at: float | None = None  # their last key press or click
        self._since: float | None = None  # when this pause began
        self._rested_at: float | None = None  # when the last list of lines was done
        self.outdated = False  # lines planned before the pause may still arrive: they must not run

    @property
    def on(self) -> bool:
        return self._since is not None

    def used(self) -> None:
        """The user pressed a key or clicked. Called from the input hook's thread, so it only notes the time."""
        self._used_at = self._now()

    @property
    def noted(self) -> bool:
        """The user has used the computer since the request began."""
        return self._used_at is not None

    def recent(self) -> bool:
        return self._used_at is not None and self._now() - self._used_at < RECENT_S

    def quiet(self) -> bool:
        return self._used_at is None or self._now() - self._used_at >= RESUME_AFTER_S

    def too_long(self) -> bool:
        return self._since is not None and self._now() - self._since >= PAUSE_MAX_S

    def begin(self) -> None:
        self._since, self._rested_at, self.outdated = self._now(), None, True

    def lines_done(self) -> None:
        """The planner has the results of its last list of lines."""
        self._rested_at = self._now()

    def lines_came(self) -> None:
        """A new list of lines. Planned after a fresh look, unless it came right behind the last one."""
        if self._rested_at is not None and self._now() - self._rested_at >= PLANNING_TAKES_S:
            self.outdated = False
        self._rested_at = None

    def end(self) -> None:
        self._since = None

    def clear(self) -> None:
        """A new request, or a stop: nothing from before counts."""
        self._used_at = self._since = self._rested_at = None
        self.outdated = False
