"""The first page of the settings window: everything that is not about who plans."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QComboBox, QKeySequenceEdit, QLineEdit, QPushButton, QVBoxLayout, QWidget

from .. import __version__, settings
from ..words import COMPUTER, IS_MAC, NOTES_APP
from .controls import PAGE_TITLE, Card, Switch, heading, page_layout, soft
from .tray import MODE_NAMES, display_names

FIELD_WIDTH = 230
NOTE = 13  # pixels


# What Qt calls the keys that have another name in the settings. On a Mac its Ctrl is the Cmd key, and its Meta is Ctrl.
QT_NAMES = {"cmd": "ctrl", "win": "ctrl", "ctrl": "meta", "option": "alt"} if IS_MAC else {"win": "meta"}
OUR_NAMES = {"ctrl": "cmd", "meta": "ctrl"} if IS_MAC else {"meta": "win"}


def _renamed(text: str, names: dict[str, str]) -> str:
    return "+".join(names.get(part, part) for part in text.lower().split("+"))


def shortcut_keys(text: str) -> QKeySequence:
    return QKeySequence(_renamed(text, QT_NAMES))


def shortcut_text(keys: QKeySequence) -> str:
    """ "ctrl+space", as the settings have it."""
    return _renamed(keys.toString(QKeySequence.SequenceFormat.PortableText), OUR_NAMES)


class GeneralPage(QWidget):
    hotkey_chosen = Signal(str)
    mode_chosen = Signal(str)
    display_chosen = Signal(int)
    confirmations_chosen = Signal(bool)
    listening_chosen = Signal(bool)
    wake_word_chosen = Signal(str)
    auto_update_chosen = Signal(bool)
    transcript_chosen = Signal(bool)
    update_requested = Signal()

    def __init__(self, display_count: int) -> None:
        super().__init__()
        self._current = settings.Settings()
        self.hotkey = QKeySequenceEdit()
        self.hotkey.setMaximumSequenceLength(1)
        self.hotkey.setFixedWidth(FIELD_WIDTH)
        self.hotkey.editingFinished.connect(self._pick_hotkey)
        self.hotkey_note = soft("Press it to type, hold it to talk.", NOTE)
        self.mode = self._choice(MODE_NAMES, self.mode_chosen)
        self.display = self._choice(display_names(display_count), self.display_chosen)
        self.confirmations = self._switch("Ask before risky steps", self.confirmations_chosen)
        self.listening = self._switch("Always listening", self.listening_chosen)
        self.wake_word = QLineEdit()
        self.wake_word.setFixedWidth(FIELD_WIDTH)
        self.wake_word.editingFinished.connect(self._pick_wake_word)
        self.wake_note = soft(pixels=NOTE)
        self.auto_update = self._switch("Update automatically", self.auto_update_chosen)
        self.transcript = self._switch("Keep a log", self.transcript_chosen)
        self.update_button = QPushButton("Check for updates")
        self.update_button.clicked.connect(self.update_requested)

        layout = page_layout(self)
        layout.addWidget(heading("General", PAGE_TITLE))
        card = self._card(layout, "Requests")
        card.add_row("Shortcut", self.hotkey, self.hotkey_note)
        card.add_row("Mode", self.mode, "Watch only shows its plan. Act uses your mouse and keyboard.")
        card.add_row("Display", self.display, "Where Freefall looks and works.")
        card.add_row("Ask before risky steps", self.confirmations, "Sending, deleting, paying and the like.")
        card = self._card(layout, "Voice")
        card.add_row("Always listening", self.listening, "The microphone stays open, so you need no shortcut.")
        card.add_row("Wake word", self.wake_word, self.wake_note)
        card = self._card(layout, "This app")
        card.add_row(f"Version {__version__}", self.update_button)
        card.add_row("Update automatically", self.auto_update, "When nothing is running.")
        card.add_row("Keep a log", self.transcript, f"What you ask and what it answers, on this {COMPUTER} only.")
        layout.addStretch(1)

    @staticmethod
    def _card(layout: QVBoxLayout, title: str) -> Card:
        layout.addSpacing(10)
        layout.addWidget(heading(title))
        card = Card()
        layout.addWidget(card)
        return card

    @staticmethod
    def _choice(names: dict, chosen: Signal) -> QComboBox:
        box = QComboBox()
        box.setFixedWidth(FIELD_WIDTH)
        for value, name in names.items():
            box.addItem(name, value)
        box.activated.connect(lambda _index: chosen.emit(box.currentData()))  # by the user, not by show_settings
        return box

    @staticmethod
    def _switch(name: str, chosen: Signal) -> Switch:
        box = Switch(name)
        box.clicked.connect(chosen)
        return box

    def show_settings(self, current: settings.Settings) -> None:
        self._current = current
        self.hotkey.setKeySequence(shortcut_keys(current.hotkey))
        self.mode.setCurrentIndex(self.mode.findData(current.effective_mode))
        self.display.setCurrentIndex(max(0, self.display.findData(current.display)))
        self.confirmations.setChecked(current.confirmations)
        self.listening.setChecked(current.listening)
        self.wake_word.setText(current.wake_word)
        self.wake_note.setText(
            f'Start with it: "{current.effective_wake_word.title()}, open {NOTES_APP}".'
            if current.effective_wake_word
            else "Without one, everything said near the microphone is a request."
        )
        self.auto_update.setChecked(current.auto_update)
        self.transcript.setChecked(current.transcript)

    def say_about_hotkey(self, text: str) -> None:
        self.hotkey_note.setText(text)

    def _pick_hotkey(self) -> None:
        typed = self.hotkey.keySequence()
        if typed.isEmpty():  # cleared, or left in the middle: there is always a shortcut
            self.hotkey.setKeySequence(shortcut_keys(self._current.hotkey))
        elif typed != shortcut_keys(self._current.hotkey):  # "win+ctrl+f" is the same as "ctrl+win+f"
            self.hotkey_chosen.emit(shortcut_text(typed))

    def _pick_wake_word(self) -> None:
        typed = self.wake_word.text().strip().lower()
        if typed == self._current.wake_word:
            return
        if settings.WAKE_WORD.fullmatch(typed) is None:
            self.wake_note.setText("A wake word has 4 to 24 letters. Spaces are fine.")
            return
        self.wake_word_chosen.emit(typed)
