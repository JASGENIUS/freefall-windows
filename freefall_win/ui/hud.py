"""The status card: what Freefall is doing, its answer, and questions for the user.

It never takes keyboard focus, so typing by the planner goes to the user's
app. While the planner may act, the card lets mouse input pass through it, so
a click aimed at something underneath can never land on one of its buttons.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import win32
from . import theme
from .widgets import FloatingPanel, Orb

HIDE_BASE_MS = 5000
HIDE_PER_CHAR_MS = 55
HIDE_MAX_MS = 30000
COUNTDOWN_TICK_MS = 1000
MAX_BODY_CHARS = 900
MAX_SUMMARY_CHARS = 300
STOP_HINT = "Esc twice to stop"
BODY_WIDTH = theme.HUD_WIDTH - 34  # the panel's side margins and border


def hide_delay_ms(text: str) -> int:
    """How long a finished card stays: longer for a longer answer."""
    return min(HIDE_MAX_MS, HIDE_BASE_MS + HIDE_PER_CHAR_MS * len(text))


class Hud(FloatingPanel):
    confirm_answered = Signal(str, bool)

    def __init__(self) -> None:
        super().__init__(theme.HUD_WIDTH, takes_focus=False)
        self._confirm_id: str | None = None
        self._seconds_left = 0
        self._screen_rect = None

        self.orb = Orb()
        self.state = QLabel("Idle")
        self.state.setFont(theme.ui_font(11.5, QFont.Weight.DemiBold))
        self.planner = QLabel()
        self.planner.setObjectName("soft")
        self.planner.setFont(theme.ui_font(9.5))
        # A hint, not a button: while the planner acts the card passes clicks through.
        self.stop_hint = QLabel(STOP_HINT)
        self.stop_hint.setObjectName("soft")
        self.stop_hint.setFont(theme.ui_font(9.5))
        self._busy = False

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(self.orb)
        header.addWidget(self.state)
        header.addStretch(1)
        header.addWidget(self.planner)
        header.addWidget(self.stop_hint)

        self.step = QLabel()
        self.step.setObjectName("soft")
        self.step.setFont(theme.mono_font(9.5))
        # Text from the planner or the brain is shown as written, never as markup.
        self.step.setTextFormat(Qt.TextFormat.PlainText)
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        self.planner.setTextFormat(Qt.TextFormat.PlainText)
        self.body = QLabel()
        self.body.setFont(theme.ui_font(11))
        self.body.setWordWrap(True)
        self.body.setFixedWidth(BODY_WIDTH)  # a fixed width makes a wrapped label's height exact
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.allow_button = QPushButton("Allow")
        self.allow_button.setObjectName("primary")
        self.deny_button = QPushButton("Don't allow")
        self.countdown = QLabel()
        self.countdown.setObjectName("soft")
        self.countdown.setFont(theme.ui_font(9.5))
        self.allow_button.clicked.connect(lambda: self._answer(True))
        self.deny_button.clicked.connect(lambda: self._answer(False))
        self.confirm_row = QWidget()
        buttons = QHBoxLayout(self.confirm_row)
        buttons.setContentsMargins(0, 2, 0, 0)
        buttons.setSpacing(8)
        buttons.addWidget(self.allow_button)
        buttons.addWidget(self.deny_button)
        buttons.addStretch(1)
        buttons.addWidget(self.countdown)

        layout = QVBoxLayout(self.panel)
        layout.setContentsMargins(18, 14, 14, 14)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(self.step)
        layout.addWidget(self.body)
        layout.addWidget(self.confirm_row)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(COUNTDOWN_TICK_MS)
        self._countdown_timer.timeout.connect(self._tick)
        self.clear()

    # ------------------------------------------------------------- content
    def clear(self) -> None:
        self.step.clear()
        self.step.hide()
        self.body.clear()
        self.body.hide()
        self._end_confirm()

    def set_planner(self, name: str) -> None:
        self.planner.setText(name)

    @property
    def asking(self) -> bool:
        """A question is up, waiting for Allow or No."""
        return self._confirm_id is not None

    def show_busy(self, label: str) -> None:
        """The planner is thinking or acting: mouse input passes through the card."""
        self._hide_timer.stop()
        self._end_confirm()
        self.state.setText(label)
        self.orb.set_tone("busy", pulsing=True)
        self._set_busy(True)
        self._present(click_through=True)

    def show_listening(self) -> None:
        self._hide_timer.stop()
        self.clear()
        self.state.setText("Listening")
        self.orb.set_tone("busy", pulsing=True)
        self._set_busy(False)
        self._present(click_through=True)

    def show_step(self, line: str) -> None:
        metrics = QFontMetrics(self.step.font())
        self.step.setText(metrics.elidedText(line, Qt.TextElideMode.ElideRight, theme.HUD_WIDTH - 40))
        self.step.show()
        self._relayout()

    def show_result(self, label: str, text: str, tone: str) -> None:
        """The task is over: show the answer and let the card be clicked again."""
        self._end_confirm()
        self.state.setText(label)
        self.orb.set_tone(tone, pulsing=False)
        self._set_busy(False)
        self.step.hide()
        if text:
            self.body.setText(text[:MAX_BODY_CHARS])
            self.body.show()
        self._present(click_through=False)
        self._hide_timer.start(hide_delay_ms(text))

    def show_confirm(self, confirm_id: str, summary: str, seconds: float) -> None:
        """The brain waits for a yes or no. Nothing acts while it waits, so the buttons are safe to click."""
        self._hide_timer.stop()
        self._confirm_id = confirm_id
        self._seconds_left = max(0, int(seconds))
        self.state.setText("Waiting for you")
        self.orb.set_tone("wait", pulsing=True)
        self._set_busy(False)
        self.body.setText(f"Allow this step?\n{summary[:MAX_SUMMARY_CHARS]}")
        self.body.show()
        self.confirm_row.show()
        self._show_countdown()
        if self._seconds_left > 0:  # no countdown given: the brain keeps its own time limit
            self._countdown_timer.start()
        self._present(click_through=False)

    # ------------------------------------------------------------- internals
    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.stop_hint.setVisible(busy)
        self.planner.setVisible(not busy)

    def _answer(self, approved: bool) -> None:
        confirm_id = self._confirm_id
        self._end_confirm()
        if confirm_id is not None:
            self.body.hide()
            self.confirm_answered.emit(confirm_id, approved)

    def _end_confirm(self) -> None:
        self._confirm_id = None
        self._countdown_timer.stop()
        self.confirm_row.hide()

    def _tick(self) -> None:
        self._seconds_left -= 1
        if self._seconds_left <= 0:
            self._answer(False)  # no answer in time is a no
            return
        self._show_countdown()

    def _show_countdown(self) -> None:
        self.countdown.setText(f"{self._seconds_left} s" if self._seconds_left > 0 else "")

    def set_screen(self, screen_rect) -> None:
        self._screen_rect = screen_rect

    def _relayout(self) -> None:
        if self._screen_rect is not None:
            self.place(self._screen_rect)

    def _present(self, *, click_through: bool) -> None:
        self._relayout()
        if not self.isVisible():
            self.show()
        self._relayout()
        if win32.IS_WINDOWS:
            win32.set_click_through(int(self.winId()), click_through)

    def enterEvent(self, event) -> None:
        self._hide_timer.stop()  # reading it: stay
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if not self._busy and self._confirm_id is None and self.isVisible():
            self._hide_timer.start(HIDE_BASE_MS)
        super().leaveEvent(event)
