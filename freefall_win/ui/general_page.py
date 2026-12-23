"""The first page of the settings window: everything that is not about who plans."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__, settings
from .planner_page import PAGE_TITLE, heading, soft
from .tray import MODE_NAMES, display_names

FIELD_WIDTH = 260
LABEL_WIDTH = 80  # the same in each part, so that the fields line up


def shortcut_keys(text: str) -> QKeySequence:
    return QKeySequence(text.replace("win", "meta"))


def shortcut_text(keys: QKeySequence) -> str:
    """ "ctrl+space", as the settings have it. Qt calls the Windows key Meta."""
    return keys.toString(QKeySequence.SequenceFormat.PortableText).lower().replace("meta", "win")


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
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._current = settings.Settings()
        self.hotkey = QKeySequenceEdit()
        self.hotkey.setMaximumSequenceLength(1)
        self.hotkey.setFixedWidth(FIELD_WIDTH)
        self.hotkey.editingFinished.connect(self._pick_hotkey)
        self.hotkey_note = soft("Press it to type a request, hold it to talk.")
        self.mode = self._choice(MODE_NAMES, self.mode_chosen)
        self.display = self._choice(display_names(display_count), self.display_chosen)
        self.confirmations = self._switch("Ask before risky steps", self.confirmations_chosen)
        self.listening = self._switch("Always listening", self.listening_chosen)
        self.wake_word = QLineEdit()
        self.wake_word.setFixedWidth(FIELD_WIDTH)
        self.wake_word.editingFinished.connect(self._pick_wake_word)
        self.wake_note = soft()
        self.auto_update = self._switch("Update automatically", self.auto_update_chosen)
        self.transcript = self._switch("Keep a log of requests and answers on this PC", self.transcript_chosen)
        self.update_button = QPushButton("Check for updates")
        self.update_button.clicked.connect(self.update_requested)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 22, 32, 22)
        layout.setSpacing(8)
        layout.addWidget(heading("General", PAGE_TITLE))
        asking = self._form(layout, "Asking for something")
        self._row(asking, "Shortcut", self.hotkey)
        self._row(asking, "", self.hotkey_note)
        self._row(asking, "Mode", self.mode)
        self._row(asking, "Display", self.display)
        self._row(asking, "", self.confirmations)
        voice = self._form(layout, "Voice")
        self._row(voice, "", self.listening)
        self._row(voice, "Wake word", self.wake_word)
        self._row(voice, "", self.wake_note)
        app = self._form(layout, "This app")
        version = QHBoxLayout()
        version.setSpacing(12)
        version.addWidget(QLabel(__version__))
        version.addWidget(self.update_button)
        version.addStretch(1)
        self._row(app, "Version", version)
        self._row(app, "", self.auto_update)
        self._row(app, "", self.transcript)
        layout.addStretch(1)

    @staticmethod
    def _form(layout: QVBoxLayout, title: str) -> QFormLayout:
        layout.addSpacing(10)
        layout.addWidget(heading(title))
        form = QFormLayout()
        form.setHorizontalSpacing(20)
        form.setVerticalSpacing(8)
        layout.addLayout(form)
        return form

    @staticmethod
    def _row(form: QFormLayout, text: str, field: QWidget | QHBoxLayout) -> None:
        label = QLabel(text)
        label.setFixedWidth(LABEL_WIDTH)
        form.addRow(label, field)

    @staticmethod
    def _choice(names: dict, chosen: Signal) -> QComboBox:
        box = QComboBox()
        box.setFixedWidth(FIELD_WIDTH)
        for value, name in names.items():
            box.addItem(name, value)
        box.activated.connect(lambda _index: chosen.emit(box.currentData()))  # by the user, not by show_settings
        return box

    @staticmethod
    def _switch(text: str, chosen: Signal) -> QCheckBox:
        box = QCheckBox(text)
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
            f'While listening, start with it: "{current.effective_wake_word.title()}, open Notepad".'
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
