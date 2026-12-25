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

from ..system import desk
from . import theme
from .widgets import ANY_WIDTH, FloatingPanel

IDLE = "idle"  # waiting for the wake word
AWAKE = "awake"  # the wake word was said: everything said now is for Freefall, until "goodbye"
HEARING = "hearing"  # something said is being turned into text
MISSED = "missed"  # something was said, but not to Freefall
LOUD = {IDLE: (0.2, theme.NOTCH.soft), HEARING: (1.0, theme.NOTCH.ink), AWAKE: (0.6, theme.AMBER)}  # beside a notch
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
    return f'Listening for "{name}"' if name else "Listening. Just say it"


class ListeningPill(FloatingPanel):
    def __init__(self) -> None:
        super().__init__(None, takes_focus=False, radius=theme.PILL_RADIUS, chute=14)
        self.state, self.heard = IDLE, ""
        self.panel.setFixedHeight(theme.PILL_HEIGHT)
        self.label = QLabel()
        self.label.setFont(theme.text_font(12.5, QFont.Weight.Medium))
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row = QHBoxLayout(self.panel)
        row.setContentsMargins(12, 0, 14, 1)
        row.setSpacing(7)
        row.addWidget(self.chute)
        row.addWidget(self.label)
        self.show_state(IDLE, "")

    def show_state(self, state: str, wake_word: str, heard: str = "") -> None:
        self.state, self.heard = state, heard
        self.label.setText(pill_text(state, wake_word, heard))
        # Turned around while everything said is taken as a request: nobody should overlook that.
        self.set_signal(theme.YOUR_TURN if state == AWAKE else theme.AT_WORK, loud=state == AWAKE)

    def _change_to(self, in_notch: bool) -> None:
        super()._change_to(in_notch)
        if not in_notch:  # as wide as its words again
            self.setMinimumWidth(0)
            self.setMaximumWidth(ANY_WIDTH)

    def arrange(self) -> None:
        """In a notch bars are enough while it listens. Words come below it when they say something new."""
        if self.notch is not None:
            self.panel.setVisible(self.state in (AWAKE, MISSED))
            self.ears.bars.show_level(*LOUD.get(self.state, LOUD[IDLE]))
            self.ears.show_only(self.ears.bars)
            self.set_width(self.notch.width() + 2 * theme.EAR)
            self.ears.sit(self.notch, low=True)  # with words below it too: it is no wider then
            return
        super().arrange()

    def present(self, screen_rect) -> None:
        """Show it at the top of `screen_rect`, or move it there."""
        self.place(screen_rect)
        if not self.isVisible():
            self.show()
            self.place(screen_rect)  # a window that was never shown ignores the first move
            desk.set_click_through(int(self.winId()), True)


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
