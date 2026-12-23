"""Watching for the user while a task runs: Esc twice, and a key press or click of theirs.

Windows hands every key press and every movement of the mouse to whoever watches, and waits for the answer before
anything else gets it. Freefall answers from Python, and Python stands still for most of a second at a time while the
speech model loads: the mouse of the whole PC stood still with it, right after each start. So Freefall watches from
the start of a request to its end, and a PC on which nothing runs never notices it.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any


class UserWatch:
    """`make` builds upstream's UserInputMonitor, which works once: each time there is a new one."""

    def __init__(self, make: Callable[..., Any], killswitch: Any, on_input: Callable, on_escape: Callable) -> None:
        self._make, self._killswitch = make, killswitch
        self._on_input, self._on_escape = on_input, on_escape
        self._monitor: Any = None

    @property
    def on(self) -> bool:
        return self._monitor is not None and not self._monitor.error

    def start(self) -> str:
        """Watch from now on. Returns what went wrong, or nothing."""
        if self.on:
            return ""
        self.stop()
        self._monitor = self._make(self._killswitch, self._on_input, self._on_escape)
        self._monitor.start()
        error = self._monitor.error or ""
        if error:
            self.stop()
        return error

    def stop(self) -> None:
        monitor, self._monitor = self._monitor, None
        if monitor is not None:
            with contextlib.suppress(Exception):  # its thread may never have started
                monitor.stop()

    def use(self, killswitch: Any) -> None:
        """What Esc twice sets off from now on."""
        self._killswitch = killswitch
        if self._monitor is not None:
            self._monitor.killswitch = killswitch
