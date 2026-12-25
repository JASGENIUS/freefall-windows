"""The status card: what Freefall is doing, its answer, and questions for the user.

It never takes keyboard focus, so typing by the planner goes to the user's
app. While the planner may act, the card lets mouse input pass through it, so
a click aimed at something underneath can never land on one of its buttons.

In the notch of a MacBook it is only a small sign while Freefall works, and
comes down when there is something to read or to answer.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..system import desk
from . import theme
from .notch import wide_beside
from .widgets import FloatingPanel, StepMarks

HIDE_BASE_MS = 5000
HIDE_PER_CHAR_MS = 55
HIDE_MAX_MS = 30000
COUNTDOWN_TICK_MS = 1000
MAX_BODY_CHARS = 900
MAX_SUMMARY_CHARS = 300
BREAK_HERE = "\u200b"  # takes no room, and a line may end there
STOP_HINT = "Esc twice to stop"
TALK_HINT = "Let go when you have said it."
QUESTION = "Allow this step?"
WORKING = "Working"  # the brain's word for any step: the step's own name says more
PAUSED = "Paused"  # the user is using the computer: it is their turn
TRANSCRIBING = "Transcribing"  # what was said becomes text: no task yet
TELL_MS = 4000  # how long the card stays down for a line that is news, in a notch
SIDE, BESIDE = 18, 12  # around everything, and between the parachute and the words
CHUTE = 26
BODY_WIDTH = theme.HUD_WIDTH - 2 * SIDE - CHUTE - BESIDE
MARGINS = (SIDE, 14, SIDE, 16)
NOTCH_SIDE = 18
NOTCH_MARGINS = (NOTCH_SIDE, 5, NOTCH_SIDE, 16)  # below the notch


@dataclass(frozen=True)
class Card:
    """What the card says, for showing it somewhere else too."""

    kind: str = "none"  # or "busy", "listening", "asking", "result"
    title: str = ""
    line: str = ""
    text: str = ""
    signal: str = ""  # one of theme.SIGNALS
    id: str = ""  # of the question

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def hide_delay_ms(text: str) -> int:
    """How long a finished card stays: longer for a longer answer."""
    return min(HIDE_MAX_MS, HIDE_BASE_MS + HIDE_PER_CHAR_MS * len(text))


def _label(font: QFont, name: str = "") -> QLabel:
    """Text from the planner or the brain is shown as written, never as markup."""
    label = QLabel()
    label.setObjectName(name)
    label.setFont(font)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


class Hud(FloatingPanel):
    confirm_answered = Signal(str, bool)
    says = Signal(object)  # the Card, each time it is another one
    comes = Signal()  # it is about to be shown: whatever else hangs there has to go

    def __init__(self) -> None:
        super().__init__(theme.HUD_WIDTH, takes_focus=False, chute=CHUTE)
        self._confirm_id: str | None = None
        self._seconds_left = 0
        self._screen_rect: QRect | None = None
        self._busy = False
        self._hinting = False  # the line under the title says how to talk
        self._action = ""
        self._line = ""  # the line under the title, whole: the card cuts it to its width
        self._telling = False  # there is a line to read, although Freefall is at work
        self._knows_how_to_stop = False  # it was on the card once: the small sign in a notch does not say it
        self.card = Card()

        self.state = _label(theme.title_font(17))
        self.step = _label(theme.text_font(13), "soft")
        self.body = _label(theme.text_font(14))
        self.body.setWordWrap(True)
        self.body.setFixedWidth(BODY_WIDTH)  # a fixed width makes a wrapped label's height exact
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.marks = StepMarks()
        self.marks.set_ink(self.greys.ink)
        # A hint, not a button: while the planner acts the card passes clicks through.
        self.stop_hint = _label(theme.text_font(12.5, QFont.Weight.Medium), "soft")
        self.stop_hint.setText(STOP_HINT)

        self._beside = beside = QHBoxLayout(self.panel)
        beside.setContentsMargins(*MARGINS)
        beside.setSpacing(BESIDE)
        beside.addWidget(self.chute, 0, Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout()
        layout.setSpacing(3)
        beside.addLayout(layout, 1)
        layout.addWidget(self.state)
        layout.addWidget(self.step)
        layout.addWidget(self.body)
        layout.addWidget(self._build_work_row())
        layout.addWidget(self._build_confirm_row())

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)
        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(COUNTDOWN_TICK_MS)
        self._countdown_timer.timeout.connect(self._tick)
        self._tell_timer = QTimer(self)
        self._tell_timer.setSingleShot(True)
        self._tell_timer.setInterval(TELL_MS)
        self._tell_timer.timeout.connect(self._told)
        self.clear()

    def _build_work_row(self) -> QWidget:
        self.work_row = QWidget()
        row = QHBoxLayout(self.work_row)
        row.setContentsMargins(0, 4, 0, 0)
        row.setSpacing(16)
        row.addWidget(self.marks, 1)
        row.addWidget(self.stop_hint)
        return self.work_row

    def _build_confirm_row(self) -> QWidget:
        self.allow_button = QPushButton("Allow")
        self.allow_button.setObjectName("solid")
        self.deny_button = QPushButton("Don't allow")
        for button, approved in ((self.allow_button, True), (self.deny_button, False)):
            button.setFont(theme.text_font(13.5, QFont.Weight.DemiBold))
            button.setFixedHeight(theme.BUTTON_HEIGHT)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, answer=approved: self._answer(answer))
        self.countdown = _label(theme.text_font(13), "soft")
        self.confirm_row = QWidget()
        row = QHBoxLayout(self.confirm_row)
        row.setContentsMargins(0, 10, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.allow_button)
        row.addWidget(self.deny_button)
        row.addStretch(1)
        row.addWidget(self.countdown)
        return self.confirm_row

    # ------------------------------------------------------------- content
    def clear(self) -> None:
        self._action, self._hinting = "", False
        self._set_steps(0)
        self.step.clear()
        self.step.hide()
        self.body.clear()
        self.body.hide()
        self._end_confirm()

    @property
    def asking(self) -> bool:
        """A question is up, waiting for Allow or No."""
        return self._confirm_id is not None

    def show_busy(self, label: str) -> None:
        """The planner is thinking or acting: mouse input passes through the card."""
        self._hide_timer.stop()
        self._end_confirm()
        self.state.setText(self._action if label == WORKING and self._action else label)
        self.set_signal(theme.YOUR_TURN if label == PAUSED else theme.AT_WORK)
        self._set_busy(True)
        if self._hinting:
            self._hinting = False
            self.step.clear()
        self.step.setVisible(bool(self.step.text()))  # a question was in its place
        line = self._line if self.step.text() else ""
        self._say(Card("busy", self.state.text(), line, signal=theme.YOUR_TURN if label == PAUSED else theme.AT_WORK))
        if not self._knows_how_to_stop and label != TRANSCRIBING:
            self._knows_how_to_stop = True
            self._tell()
        self._present(click_through=True)

    def show_action(self, words: str, steps: int) -> None:
        """What it is doing right now, and how many steps it has done."""
        self._set_steps(steps)
        if words:
            self._action = words
            if self._busy:
                self.state.setText(words)
                self._say(replace(self.card, title=words))

    def _set_steps(self, steps: int) -> None:
        self.marks.set_steps(steps)
        if self.ears is not None:
            self.ears.marks.set_steps(steps)

    def show_news(self, line: str) -> None:
        """A line the user should read although Freefall is at work, such as what it heard them say."""
        self._tell()
        self.show_step(line)

    def show_level(self, level: float) -> None:
        """How loud the microphone hears the user, from 0 to 1."""
        if self.notch is not None:
            self.ears.bars.show_level(level)

    def show_listening(self) -> None:
        self._hide_timer.stop()
        self.clear()
        self.state.setText("Listening")
        self.set_signal(theme.AT_WORK)
        self._set_busy(False)
        self.show_step(TALK_HINT)
        self._hinting = True
        self._say(Card("listening", self.state.text()))
        self._present(click_through=True)

    def show_step(self, line: str) -> None:
        self._line = line
        self._fit_step()
        self.step.show()
        self._relayout()
        self._say(replace(self.card, line=line))

    def show_result(self, label: str, text: str, tone: str) -> None:
        """The task is over: show the answer and let the card be clicked again."""
        self._end_confirm()
        self.state.setText(label)
        self.set_signal(theme.TONES[tone])
        self._set_busy(False)
        self.step.hide()
        if text:
            self.body.setText(text[:MAX_BODY_CHARS])
            self.body.show()
        self.say_result(label, text, tone)
        self._present(click_through=False)
        self._hide_timer.start(hide_delay_ms(text))

    def say_result(self, label: str, text: str, tone: str) -> None:
        """An answer that is on the screen somewhere else already: only the phone hears of it from here."""
        self._say(Card("result", label, text=text, signal=theme.TONES[tone]))

    def show_confirm(self, confirm_id: str, summary: str, seconds: float) -> None:
        """The brain waits for a yes or no. Nothing acts while it waits, so the buttons are safe to click."""
        self._hide_timer.stop()
        self._confirm_id = confirm_id
        self._seconds_left = max(0, int(seconds))
        self.state.setText(QUESTION)
        self.set_signal(theme.YOUR_TURN)
        self._set_busy(False)
        self.step.hide()
        self.body.setText(self._to_agree_to(summary))
        self.body.show()
        self.confirm_row.show()
        self._say(Card("asking", QUESTION, text=summary, signal=theme.YOUR_TURN, id=confirm_id))
        self._show_countdown()
        if self._seconds_left > 0:  # no countdown given: the brain keeps its own time limit
            self._countdown_timer.start()
        self._present(click_through=False)

    # ------------------------------------------------------------- internals
    def _to_agree_to(self, summary: str) -> str:
        """The step in question, with nothing running off the card. Qt only breaks lines between words, and a path
        or a link is one word."""
        if len(summary) > MAX_SUMMARY_CHARS:
            summary = f"{summary[:MAX_SUMMARY_CHARS].rstrip()} ..."
        width_of = self.body.fontMetrics().horizontalAdvance
        room = self.body.maximumWidth()
        return re.sub(r"\S+", lambda w: BREAK_HERE.join(w[0]) if width_of(w[0]) > room else w[0], summary)

    def _dress(self, *scheme) -> None:
        super()._dress(*scheme)
        if marks := getattr(self, "marks", None):  # the first time there are none yet
            marks.set_ink(self.greys.ink)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.work_row.setVisible(busy)

    def _say(self, card: Card) -> None:
        if card != self.card:
            self.card = card
            self.says.emit(card)

    def answer(self, confirm_id: str, approved: bool) -> None:
        """An answer from somewhere else. It only counts for the question that is up now."""
        if confirm_id and confirm_id == self._confirm_id:
            self._answer(approved)

    def _answer(self, approved: bool) -> None:
        confirm_id = self._confirm_id
        self._end_confirm()
        if confirm_id is not None:
            self.body.hide()
            self._say(Card())
            self.confirm_answered.emit(confirm_id, approved)

    def _end_confirm(self) -> None:
        if self._confirm_id is not None:
            self.body.hide()  # the question itself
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
        if self.ears is not None:
            self.ears.note.setText(self.countdown.text())

    def set_screen(self, screen_rect: QRect) -> None:
        self._screen_rect = screen_rect

    # ------------------------------------------------------------- in a notch
    def _tell(self) -> None:
        self._telling = True
        self._tell_timer.start()

    def _told(self) -> None:
        self._telling = False
        if self.notch is not None and self.isVisible():
            self._relayout()

    def _is_small(self) -> bool:
        """Only a sign beside the notch: nothing on the card has to be read."""
        working = self.card.kind == "busy" and self.card.signal != theme.YOUR_TURN and not self._telling
        return working or self.card.kind == "listening"

    def _change_to(self, in_notch: bool) -> None:
        super()._change_to(in_notch)
        self._beside.setContentsMargins(*(NOTCH_MARGINS if in_notch else MARGINS))
        for part in (self.marks, self.countdown):  # they have their place beside the notch
            part.setVisible(not in_notch)
        if in_notch:
            self.ears.marks.set_steps(self.marks.steps)
            self.ears.note.setText(self.countdown.text())
        else:
            self._set_words_width(BODY_WIDTH)
            self.set_width(theme.HUD_WIDTH)

    def _set_words_width(self, width: int) -> None:
        """A card in a notch is narrow: the line under the title gets a second one there."""
        self.step.setWordWrap(self.notch is not None)
        if width != self.body.maximumWidth():
            self.body.setFixedWidth(width)
            self.step.setFixedWidth(width)
            if self.step.text():
                self._fit_step()

    def _fit_step(self) -> None:
        """Cut the line under the title to the room there is. The end of a line can stay empty when it wraps."""
        room = self.body.maximumWidth() * (1.75 if self.notch is not None else 1)
        cut = QFontMetrics(self.step.font()).elidedText(self._line, Qt.TextElideMode.ElideRight, int(room))
        self.step.setText(cut)

    def arrange(self) -> None:
        if self.notch is not None:
            self._arrange_in_notch()
        super().arrange()

    def _arrange_in_notch(self) -> None:
        ears, width = self.ears, wide_beside(self.notch)
        self._set_words_width(width - 2 * NOTCH_SIDE)
        if self._is_small():
            self.panel.hide()
            ears.show_only(ears.bars if self.card.kind == "listening" else ears.marks)
            self.set_width(self.notch.width() + 2 * theme.EAR)
            return
        self.panel.show()
        ears.show_only(*{"busy": (ears.marks,), "asking": (ears.note,)}.get(self.card.kind, ()))
        self.set_width(width)

    def _relayout(self) -> None:
        if self._screen_rect is not None:
            self.place(self._screen_rect)

    def _present(self, *, click_through: bool) -> None:
        self._relayout()
        if not self.isVisible():
            self.comes.emit()
            self.show()
            self._relayout()  # a window that was never shown ignores the first move
        desk.set_click_through(int(self.winId()), click_through)

    def hideEvent(self, event) -> None:
        if self.card.kind != "result":  # an answer can still be read elsewhere once it is gone from here
            self._say(Card())
        super().hideEvent(event)

    def enterEvent(self, event) -> None:
        self._hide_timer.stop()  # reading it: stay
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if not self._busy and self._confirm_id is None and self.isVisible():
            self._hide_timer.start(HIDE_BASE_MS)
        super().leaveEvent(event)
