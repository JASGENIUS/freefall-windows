"""Pictures of the screen, taken only when somebody needs them.

Upstream's capture takes pictures for as long as it runs and sends one when the
whole picture changed by a set average amount, or every two seconds. On a wide
desktop a chess move or a ticked box is far below that amount, so the planner
could look at a picture up to two seconds old, taken before its own click
showed. Here:

- With no request running, no picture is taken.
- While steps run, upstream's rule holds. The brain refuses a step when the
  spot it aims at looks different from when the steps began, so more pictures
  at that point would only make it refuse more.
- Once the steps are through and the planner is about to look, a picture is
  taken at once, and after that every change big enough to see is sent.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections import deque
from collections.abc import Callable, Sequence
from typing import Any, NamedTuple

from freefall.capture.capturer import Capturer
from freefall.capture.gate import ChangeGate
from PIL import Image, ImageChops

CHANGE_THRESHOLD = 1.5  # upstream's rule: the average change of the whole picture
HEARTBEAT_S = 2.0
PIXEL_CHANGE = 24  # out of 255: more than what JPEG or a fade in its last moments does
VISIBLE_PIXELS = 80  # a changed square of about 9 by 9; a blinking caret or the clock's minute is less
LONG_WAIT_MS = 1000  # a shorter wait is for a menu to open: it always runs in full
OWN_EFFECT_S = 0.7  # what changes this soon is the step before the wait, not what is waited for
STILL_S = 0.6  # unchanged this long: come to rest
OWN_STILL_S = 1.5  # the same, when all that changed is the step before the wait
# What these do shows at once or not at all. Enter or a double-click may start a program, which takes its time.
SHOWN_AT_ONCE = frozenset({"click", "drag", "scroll", "move"})
WAIT_POLL_S = 0.05
STARTED_LINES = 64  # more than one call has


class Step(NamedTuple):
    """The line that ran right before a wait."""

    verb: str
    at: float  # when it began, on the session's clock


class PlannerCall:
    """Which line ends the planner's call. The lines come in one at a time from the brain, and what is in the call
    comes from the planner itself, on a way of its own: either may be first."""

    def __init__(self) -> None:
        self._lines: tuple[str, ...] = ()  # of the newest call that was announced
        self._started: deque[str] = deque(maxlen=STARTED_LINES)  # since the last call ended
        self.at_last_line = False  # stays False when the planner does not say what is in its calls

    def announce(self, lines: Sequence[str]) -> None:
        self._next_call()
        self._lines = tuple(lines)
        self._compare()

    def started(self, line: str) -> None:
        self._next_call()
        self._started.append(line)
        self._compare()

    @property
    def at_first_line(self) -> bool:
        return len(self._started) == 1

    def _next_call(self) -> None:
        if self.at_last_line:  # that call is over: its lines say nothing about the ones that follow
            self._lines = ()
            self._started.clear()

    def _compare(self) -> None:
        count = len(self._lines)
        self.at_last_line = count > 0 and tuple(self._started)[-count:] == self._lines


def differs(a: Image.Image | None, b: Image.Image) -> bool:
    """Whether somebody would see the difference between two pictures."""
    if a is None or a.size != b.size:
        return True
    change = ImageChops.difference(a, b)
    if change.getbbox() is None:
        return False
    return sum(change.convert("L").histogram()[PIXEL_CHANGE:]) >= VISIBLE_PIXELS


class SharpGate:
    """Decides which pictures are sent: upstream's rule, plus a sharper one while the planner looks."""

    def __init__(self, heartbeat_s: float = HEARTBEAT_S) -> None:
        self._upstream = ChangeGate(CHANGE_THRESHOLD, heartbeat_s)
        self._last: Image.Image | None = None
        self._sent: Image.Image | None = None
        self.sharp = False
        self.wanted_since: float | None = None  # a picture taken at or after this time is sent whatever it shows
        self.changed_at: float | None = None  # when the screen last changed visibly

    def check(self, img: Image.Image, t: float) -> tuple[bool, bool, float]:
        keep, changed, score = self._upstream.check(img, t)
        if self._last is not None and differs(self._last, img):
            self.changed_at = t
        self._last = img
        if self.wanted_since is not None and t >= self.wanted_since:
            self.wanted_since, keep = None, True
        if not keep and self.sharp and differs(self._sent, img):
            keep = changed = True
        if keep:
            self._sent = img
        return keep, changed, score


class ScreenWatch(Capturer):
    """Upstream's capture loop, able to rest and to take a picture on demand."""

    def __init__(self, backend: Any, display: Any, clock: Any, ring: Any, *, heartbeat_s=HEARTBEAT_S, **options: Any):
        super().__init__(backend, display, clock, ring, gate=SharpGate(heartbeat_s), **options)
        self._resting = True
        self._wake = threading.Event()

    @property
    def changed_at(self) -> float | None:
        return self.gate.changed_at

    def rest(self) -> None:
        """The request is over: take no more pictures."""
        self._resting = True

    def resume(self) -> None:
        """A request begins, or steps are about to run."""
        self.gate.sharp = False
        if self._resting:
            self._resting = False
            self._now()

    def look(self) -> None:
        """The steps are through: the planner looks next, so send what is there now and whatever changes."""
        if not self._resting:
            self.gate.sharp = True
            self._now()

    def _now(self) -> None:
        self.gate.wanted_since = self.clock.now()
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        super().stop()

    def _run(self) -> None:
        period = 1.0 / max(self.fps, 0.1)
        while True:
            self._wake.clear()
            if self._stop.is_set():  # looked at after the clear, so that a stop just before it is not lost
                return
            began = time.monotonic()
            if not self._resting or self.ring.newest() is None:  # the brain needs one picture to start with
                try:
                    self.capture_once()
                except Exception as exc:  # noqa: BLE001 - a locked screen, a display that went away
                    self.stats["errors"] += 1
                    self.last_error = str(exc)
                    if self.on_capture_lost is not None and not self._stop.is_set() and self.ring.newest() is not None:
                        self.on_capture_lost()
                        return
            idle = self._resting and self.ring.newest() is not None
            self._wake.wait(None if idle else max(0.0, period - (time.monotonic() - began)))


async def wait_for_screen(
    ms: int,
    watch: Any,
    clock: Any,
    stopped: Callable[[], bool],
    cut_short: Callable[[], bool] = lambda: False,
    *,
    before: Step | None = None,
    is_last: Callable[[], bool] = lambda: False,
) -> bool:
    """A long wait: ends early once the screen has changed and come to rest. False when it was stopped.

    The planner has to guess how long an opponent or a page will take, and
    guesses long. Changes right at the start are the planner's own step showing.
    They end the wait only after a longer rest, and only when the planner looks
    next (`is_last`): a step that came too early could land in the wrong place,
    while a look that came too early costs one more look."""
    began = clock.now()
    while (elapsed := clock.now() - began) < ms / 1000:
        if stopped():
            return False
        if cut_short():
            return True
        changed = watch.changed_at
        if changed is not None:
            still_s = clock.now() - changed
            own_effect_s = 0.0 if before is None and is_last() else OWN_EFFECT_S  # there was no step to show
            if changed - began >= own_effect_s and still_s >= STILL_S:
                return True
            shown = before is not None and before.verb in SHOWN_AT_ONCE and changed >= before.at
            if shown and still_s >= OWN_STILL_S and is_last():
                return True
        await asyncio.sleep(min(WAIT_POLL_S, ms / 1000 - elapsed))
    return not stopped()
