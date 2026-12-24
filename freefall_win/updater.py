"""When Freefall looks for a newer version, when it changes over, and what it says about it.

updates.py does the work, on threads of its own. This decides, on the interface thread: a check soon after the start
and every hour, a fetch when nothing is running, and the change once nothing has been running for a minute.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from . import __version__, updates
from .update_helper import UPDATED
from .updates import UpdateError
from .words import COMPUTER, MENU

log = logging.getLogger("freefall_win")

UP_AFTER_MS = 3000  # a Freefall whose windows have worked this long counts as running
FIRST_CHECK_MS = 30_000  # after the start, which is busy enough
CHECK_EVERY_MS = 60 * 60 * 1000
LOOK_EVERY_MS = 5000  # whether nothing is running
QUIET_S = 60.0  # nothing has to have been going on for this long before Freefall restarts by itself
QUIET_ASKED_S = 5.0  # and when the user asked for the update
CHECKS_LEFT_OUT = 5  # after a download that failed: the next try is six hours later

NOTHING, CHECKING, TO_FETCH, FETCHING, TO_CHANGE, CHANGING = "", "check", "to fetch", "fetch", "to change", "change"
LABEL = "Update"


class Updater(QObject):
    said = Signal(str, str, str)  # label, text and tone for the card
    offered = Signal(str)  # a version the user can choose to install, or "" when there is none to choose
    leaving = Signal()  # the helper waits for this Freefall to close
    _finished = Signal(object, object)  # from a worker thread: what to do next, and what came out

    def __init__(self, idle: Callable[[], bool]) -> None:
        super().__init__()
        self._idle = idle  # nothing is running, being said, asked or read
        self._automatic = False
        self._asked = False  # the user started this one, so they are told how it goes
        self._step = NOTHING
        self._version = ""  # the one being fetched or waiting
        self._offer = ""
        self._left_out = 0
        self._quiet_since: float | None = None
        self._install: updates.Install | None = None
        self._stop = threading.Event()
        self._finished.connect(self._on_finished)
        self._checks = self._timer(CHECK_EVERY_MS, self._check_by_itself)
        self._looks = self._timer(LOOK_EVERY_MS, self._look)

    def _timer(self, every_ms: int, do: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(every_ms)
        timer.timeout.connect(do)
        return timer

    # ------------------------------------------------------------- start and stop
    def start(self, automatic: bool) -> None:
        QTimer.singleShot(UP_AFTER_MS, self._up)
        self.set_automatic(automatic)

    def stop(self) -> None:
        """Freefall is closing: a download ends with it."""
        self._stop.set()
        self._checks.stop()
        self._looks.stop()

    def set_automatic(self, on: bool) -> None:
        if on == self._automatic:
            return
        self._automatic = on
        if on:
            self._checks.start()
            QTimer.singleShot(FIRST_CHECK_MS, self._check_by_itself)
            return
        self._checks.stop()
        if not self._asked and self._step in (TO_FETCH, TO_CHANGE):
            self._to(NOTHING)

    def _up(self) -> None:
        if self._stop.is_set():
            return
        updates.say_running()
        result = updates.last_result()
        if result is None:
            return
        how, version = result
        log.info("update to %s: %s", version, how)
        if how == UPDATED:
            self.said.emit("Updated", f"Freefall is now version {version}.", "done")
        else:
            self.said.emit(
                LABEL,
                f"Version {version} did not work on this {COMPUTER}, so version {__version__} is back. "
                "What went wrong is in update.log.",
                "error",
            )

    # ------------------------------------------------------------- checking
    def ask(self) -> None:
        """The user picked "Check for updates", or "Update to ..." when a version was offered."""
        if self._step not in (NOTHING, CHECKING):
            self._asked = True
            self._tell(self._progress())
        elif self._offer:
            self._asked = True
            self._begin(self._offer)
        elif self._step == NOTHING:
            self._tell("Looking for a newer version.")
            self._check(asked=True)
        else:
            self._asked = True

    def _check_by_itself(self) -> None:
        if not self._automatic or self._step != NOTHING:
            return
        if self._left_out:
            self._left_out -= 1
            return
        self._check(asked=False)

    def _check(self, *, asked: bool) -> None:
        self._asked, self._step = asked, CHECKING
        self._in_background(updates.latest, self._checked)

    def _checked(self, result: str | None | UpdateError) -> None:
        self._step = NOTHING
        if isinstance(result, UpdateError):
            self._report(str(result), tone="error")
        elif result is None or not updates.is_newer(result):
            self._offered("")
            if self._asked:
                self._tell(f"Version {__version__} is the newest one.", tone="done")
        else:
            self._newer(result)

    def _newer(self, version: str) -> None:
        self._install = self._install or updates.find_install()
        kind, folder = self._install.kind, self._install.folder
        if kind == updates.SOURCE and updates.version_on_disk(folder) != version:
            self._report(f"Version {version} is out. This Freefall runs from {folder.parent}: update that folder.")
        elif kind == updates.OTHER:
            self._report(f"Version {version} is out. Update Freefall the way you installed it, or see the README.")
        elif self._automatic and (self._asked or not updates.gave_up_on(version)):
            self._begin(version)
        else:  # the user wants to choose the moment, or it did not work here before
            self._offered(version)
            self._report(f'Version {version} is out. Pick "Update to {version}" in the {MENU} to install it.')

    def _offered(self, version: str) -> None:
        self._offer = version
        self.offered.emit(version)

    # ------------------------------------------------------------- fetching and changing over
    def _begin(self, version: str) -> None:
        log.info("update: version %s is out", version)
        self._version = version
        self._offered("")
        self._to(TO_FETCH)
        if self._asked:
            self._fetch()
            self._tell(self._progress())

    def _to(self, step: str) -> None:
        """The next step, which for some waits until nothing is running."""
        self._step, self._quiet_since = step, None
        if step in (TO_FETCH, TO_CHANGE):
            self._looks.start()
        else:
            self._looks.stop()

    def _look(self) -> None:
        if not self._idle():
            self._quiet_since = None
            return
        now = time.monotonic()
        if self._quiet_since is None:
            self._quiet_since = now
        if self._step == TO_FETCH:
            self._fetch()
        elif self._step == TO_CHANGE and now - self._quiet_since >= (QUIET_ASKED_S if self._asked else QUIET_S):
            self._change()

    def _fetch(self) -> None:
        version, stop = self._version, self._stop
        self._to(FETCHING)
        from_folder = self._install.kind == updates.SOURCE
        self._in_background(
            lambda: updates.try_source(version, stop) if from_folder else updates.fetch(version, stop), self._fetched
        )

    def _fetched(self, result: object) -> None:
        if isinstance(result, UpdateError):
            self._left_out = CHECKS_LEFT_OUT
            self._to(NOTHING)
            self._report(str(result), tone="error")
        elif not (self._automatic or self._asked):  # switched off meanwhile
            self._to(NOTHING)
        else:
            log.info("update: version %s is ready", self._version)
            self._to(TO_CHANGE)

    def _change(self) -> None:
        version, install = self._version, self._install
        self._to(CHANGING)
        self._in_background(lambda: updates.hand_over(version, install), self._handed_over)

    def _handed_over(self, helper: object) -> None:
        if isinstance(helper, UpdateError):
            self._left_out = CHECKS_LEFT_OUT
            self._to(NOTHING)
            self._report(str(helper), tone="error")
        elif not (self._automatic or self._asked):  # switched off in this very moment
            helper.kill()
            self._to(NOTHING)
        elif not self._idle():  # or something was asked: that goes first
            helper.kill()
            self._to(TO_CHANGE)
        else:
            self._leave(helper)

    def _leave(self, helper: subprocess.Popen) -> None:
        try:
            updates.go(helper)
        except UpdateError as exc:
            self._handed_over(exc)
            return
        log.info("update: closing for version %s", self._version)
        self.leaving.emit()

    def _progress(self) -> str:
        if self._step in (TO_FETCH, FETCHING):
            return f"Getting version {self._version}. Freefall restarts by itself when it is ready."
        return (
            f"Version {self._version} is ready. Freefall restarts when nothing is running and its settings are closed."
        )

    # ------------------------------------------------------------- telling
    def _report(self, text: str, *, tone: str = "idle") -> None:
        """It goes no further for now. Only somebody who asked is told."""
        log.info("update: %s", text)
        if self._asked:
            self._tell(text, tone=tone)

    def _tell(self, text: str, *, tone: str = "idle") -> None:
        self.said.emit(LABEL, text, tone)

    def _in_background(self, work: Callable[[], object], then: Callable[[object], None]) -> None:
        def run() -> None:
            try:
                result = work()
            except UpdateError as exc:
                result = exc
            except Exception:
                log.exception("update")
                result = UpdateError("The update did not work. What went wrong is in app.log.")
            self._finished.emit(then, result)

        threading.Thread(target=run, name="freefall-update", daemon=True).start()

    def _on_finished(self, then: Callable[[object], None], result: object) -> None:
        if not self._stop.is_set():
            then(result)
