"""The listening pill: a small sign at the top of the screen that the microphone is open.

It is there the whole time Freefall is always listening, so the user can see
that it is, and it answers what it hears: it shows that it is hearing them,
and says so when what they said did not start with the wake word. Clicks pass
through it and the planner never sees it.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel

from .. import win32
from . import theme
from .widgets import FloatingPanel, Orb

IDLE = "idle"  # waiting for the wake word
AWAKE = "awake"  # the wake word was said: everything said now is for Freefall, until "goodbye"
HEARING = "hearing"  # something said is being turned into text
MISSED = "missed"  # something was said, but not to Freefall
NOTE_S = 3.0  # how long the pill shows something heard that was not for Freefall
HEARD_LETTERS = 24  # how much of it fits


def pill_text(state: str, wake_word: str, heard: str = "") -> str:
    name = wake_word.title()
    if state == HEARING:
        return "Hearing you ..."
    if state == AWAKE:
        return 'On. Say "goodbye" to end' if name else "On. Just say it"
    if state == MISSED and heard:
        heard = " ".join(heard.split())
        return f'Heard "{heard if len(heard) <= HEARD_LETTERS else heard[: HEARD_LETTERS - 1].rstrip() + "…"}"'
    if state == MISSED:
        return f'Heard you. Start with "{name}"' if name else "Heard you, but made out no words"
    return f'Listening. Say "{name}, ..."' if name else "Listening. Just say it"


class ListeningPill(FloatingPanel):
    def __init__(self) -> None:
        super().__init__(theme.PILL_WIDTH, takes_focus=False)
        self.state, self.heard = IDLE, ""
        self.panel.setProperty("accent", "true")
        self.panel.setProperty("pill", "true")
        self.panel.setFixedHeight(theme.PILL_HEIGHT)
        self.orb = Orb()
        self.label = QLabel()
        self.label.setFont(theme.ui_font(10, QFont.Weight.DemiBold))
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        row = QHBoxLayout(self.panel)
        row.setContentsMargins(12, 4, 14, 4)
        row.setSpacing(8)
        row.addWidget(self.orb)
        row.addWidget(self.label, 1)
        self.show_state(IDLE, "")

    def show_state(self, state: str, wake_word: str, heard: str = "") -> None:
        self.state, self.heard = state, heard
        self.label.setText(pill_text(state, wake_word, heard))
        tone = {MISSED: "wait", AWAKE: "done"}.get(state, "busy")
        self.orb.set_tone(tone, pulsing=state == HEARING)

    def present(self, screen_rect) -> None:
        """Show it at the top of `screen_rect`, or move it there."""
        self.place(screen_rect)
        if not self.isVisible():
            self.show()
            self.place(screen_rect)  # a window that was never shown ignores the first move
            if win32.IS_WINDOWS:
                win32.set_click_through(int(self.winId()), True)


class Pills:
    """The same pill on every screen: wherever the user is looking, it is there."""

    def __init__(self) -> None:
        self.all = [ListeningPill()]  # one for each screen; more are made when there are more screens
        self._heard, self._heard_until = "", 0.0

    def note(self, heard: str) -> None:
        """Words, but not for Freefall. Show them for a moment, on screen only: a misheard wake word is then plain."""
        self._heard, self._heard_until = heard, time.monotonic() + NOTE_S

    def show(self, screens: list, state: str, wake_word: str) -> None:
        noted = state == IDLE and time.monotonic() < self._heard_until
        state, heard = (MISSED, self._heard) if noted else (state, "")
        while len(self.all) < len(screens):
            self.all.append(ListeningPill())
        for pill, screen in zip(self.all, screens, strict=False):
            if (state, heard) != (pill.state, pill.heard) or not pill.isVisible():
                pill.show_state(state, wake_word, heard)
            pill.present(screen.availableGeometry())
        for spare in self.all[len(screens) :]:  # a monitor was unplugged
            spare.hide()

    def hide(self) -> None:
        for pill in self.all:
            pill.hide()
