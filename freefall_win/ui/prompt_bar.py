"""The prompt bar: where the user types a request."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton

from .. import protocol, settings, win32
from . import theme
from .widgets import FloatingPanel

PLACEHOLDER = "What should I do?"
MAX_REQUEST_CHARS = 2000


def spoken_example(wake_word: str) -> str:
    """How a spoken request starts, for the hints."""
    return f"{wake_word.title()}, open Notepad" if wake_word else "Open Notepad"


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
        row = QHBoxLayout(self.panel)
        row.setContentsMargins(16, 10, 12, 11)
        row.setSpacing(8)
        row.addWidget(self.chute)
        row.addSpacing(3)
        row.addWidget(self.field, 1)
        row.addWidget(self.planner_chip)
        row.addWidget(self.mode_chip)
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

    def open(self, screen_rect) -> None:
        if win32.IS_WINDOWS:
            self._previous_window = win32.foreground_window()
        self.field.clear()
        self.place(screen_rect)
        self.show()
        self.raise_()
        if win32.IS_WINDOWS:
            win32.take_foreground(int(self.winId()))
        self.activateWindow()
        self.field.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def close_bar(self) -> None:
        """Hide and hand keyboard focus back to the window the user was in."""
        if not self.isVisible():
            return
        self.hide()
        if win32.IS_WINDOWS:
            win32.restore_foreground(self._previous_window)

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
