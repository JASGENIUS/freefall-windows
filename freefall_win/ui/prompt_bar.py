"""The prompt bar: where the user types a request."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from .. import protocol, settings
from ..system import desk
from ..words import NOTES_APP
from . import theme
from .notch import wide_beside
from .widgets import ANY_WIDTH, FloatingPanel

PLACEHOLDER = "What should I do?"
MAX_REQUEST_CHARS = 2000
MARGINS = (16, 10, 12, 11)
NOTCH_SIDE = 18
NOTCH_MARGINS = (NOTCH_SIDE - 4, 5, NOTCH_SIDE, 14)  # below the notch. A field keeps its words 4 from its edge
NOTE_BELOW = 14


def spoken_example(wake_word: str) -> str:
    """How a spoken request starts, for the hints."""
    return f"{wake_word.title()}, open {NOTES_APP}" if wake_word else f"Open {NOTES_APP}"


class PromptBar(FloatingPanel):
    submitted = Signal(str)
    planner_toggled = Signal()
    mode_toggled = Signal()

    def __init__(self) -> None:
        super().__init__(theme.PROMPT_WIDTH, takes_focus=True)
        self._previous_window = 0
        self._hotkey = settings.DEFAULT_HOTKEY

        self.field = QLineEdit()
        self.field.setPlaceholderText(PLACEHOLDER)
        self.field.setFont(theme.text_font(16))
        self.field.setMaxLength(MAX_REQUEST_CHARS)
        self.field.setAccessibleName("Request")
        self.field.returnPressed.connect(self._submit)
        self.field.textChanged.connect(self._make_room)

        self.planner_chip = self._chip("quiet", "Which model plans. Click to switch.")
        self.planner_chip.clicked.connect(self.planner_toggled)
        self.mode_chip = self._chip("mode", "Watch plans only. Act uses the real mouse and keyboard. Click to switch.")
        self.mode_chip.clicked.connect(self.mode_toggled)

        # One row: small enough to sit at the top of the screen without covering much.
        lines = QVBoxLayout(self.panel)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(0)
        self._row = row = QHBoxLayout()
        lines.addLayout(row)
        row.setContentsMargins(*MARGINS)
        row.setSpacing(8)
        row.addWidget(self.chute)
        row.addSpacing(3)
        row.addWidget(self.field, 1)
        row.addWidget(self.planner_chip)
        row.addWidget(self.mode_chip)
        self.note = QLabel()
        self.note.setObjectName("soft")
        self.note.setFont(theme.text_font(13))
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.note.hide()
        lines.addWidget(self.note)
        self._screen_rect = QRect()
        self._set_note_width(theme.PROMPT_WIDTH, MARGINS[0])
        self.show_settings(settings.Settings())

    @staticmethod
    def _chip(name: str, tooltip: str) -> QPushButton:
        chip = QPushButton()
        chip.setObjectName(name)
        chip.setFont(theme.text_font(13, QFont.Weight.Medium))
        chip.setFixedHeight(theme.CHIP_HEIGHT)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        chip.setToolTip(tooltip)
        chip.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        return chip

    def _make_room(self, text: str) -> None:
        """The bar is small: once there is something typed, the words get the planner's place."""
        self.planner_chip.setVisible(not text)

    def _set_note_width(self, width: int, side: int) -> None:
        self.note.setContentsMargins(side, 0, side, NOTE_BELOW)
        self.note.setFixedWidth(width)  # a fixed width makes a wrapped label's height exact

    def show_note(self, text: str) -> None:
        """Something to say while the bar is open. It goes below the field: a card would lie over the bar or under it."""
        self.note.setText(text)
        self.note.setVisible(bool(text))
        left, top, right, below = NOTCH_MARGINS if self.notch is not None else MARGINS
        self._row.setContentsMargins(left, top, right, NOTE_BELOW // 2 if text else below)
        if self.isVisible():
            self.place(self._screen_rect)

    def _change_to(self, in_notch: bool) -> None:
        """In a notch the mode is beside it, and the words have the row below."""
        super()._change_to(in_notch)
        (self.ears.row if in_notch else self._row).addWidget(self.mode_chip)
        self.ears.show_only()
        self._row.setContentsMargins(*(NOTCH_MARGINS if in_notch else MARGINS))
        self.field.setFont(theme.text_font(15 if in_notch else 16))
        for chip in (self.planner_chip, self.mode_chip):
            chip.setFixedHeight(theme.EAR_CHIP_HEIGHT if in_notch else theme.CHIP_HEIGHT)
            chip.setFont(theme.text_font(12.5 if in_notch else 13, QFont.Weight.Medium))

    def arrange(self) -> None:
        super().arrange()
        width, side, room = theme.PROMPT_WIDTH, MARGINS[0], ANY_WIDTH
        if self.notch is not None:
            width, side = wide_beside(self.notch), NOTCH_SIDE
            room = self.ears.room(width, self.notch)
        self.set_width(width)
        self._set_note_width(width, side)
        self.mode_chip.setMaximumWidth(room)

    def show_settings(self, current: settings.Settings) -> None:
        acting = current.effective_mode == protocol.MODE_DRIVE
        self._hotkey = current.hotkey
        self.planner_chip.setText(settings.PLANNER_NAMES[current.planner])
        self.mode_chip.setText("Act" if acting else "Watch")
        self.mode_chip.setProperty("active", "true" if acting else "false")
        self.mode_chip.style().unpolish(self.mode_chip)
        self.mode_chip.style().polish(self.mode_chip)
        what = "Freefall will use your mouse and keyboard." if acting else "Freefall will only show its plan."
        talk = f"hold {current.hotkey.title()} to talk"
        if current.listening:
            name = current.effective_wake_word.title()
            self.field.setPlaceholderText(f'Type, or say "{name} ..."' if name else "Type, or just say it")
            talk = f'say "{spoken_example(current.effective_wake_word)}" or {talk}'
        else:
            self.field.setPlaceholderText(PLACEHOLDER)
        self.field.setToolTip(f"{what} Enter to send, Esc to close, {talk}.")

    def open(self, screen_rect: QRect) -> None:
        self._previous_window, self._screen_rect = desk.foreground_window(), screen_rect
        self.field.clear()
        self.show_note("")
        self.place(screen_rect)
        self.show()
        self.raise_()
        desk.take_foreground(int(self.winId()))
        self.activateWindow()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def close_bar(self) -> None:
        """Hide and hand keyboard focus back to the window the user was in."""
        if not self.isVisible():
            return
        self.hide()
        desk.restore_foreground(self._previous_window)

    def _submit(self) -> None:
        text = self.field.text().strip()
        if not text:
            return
        self.close_bar()
        self.submitted.emit(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_bar()
            return
        super().keyPressEvent(event)
