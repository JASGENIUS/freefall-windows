"""The window that asks for an API key."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QLabel, QLineEdit, QWidget

from .widgets import app_icon

WIDTH = 460


def key_dialog(title: str, question: str, parent: QWidget | None = None) -> QInputDialog:
    """`question` is HTML. Its links open in the browser, and what is typed shows as dots."""
    dialog = QInputDialog(parent)
    dialog.setWindowTitle(title)
    dialog.setWindowIcon(app_icon())
    dialog.setTextEchoMode(QLineEdit.EchoMode.Password)
    dialog.setLabelText(question)
    label = dialog.findChild(QLabel)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setWordWrap(True)
    label.setMinimumWidth(WIDTH)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    label.setOpenExternalLinks(True)
    return dialog


def ask_key(title: str, question: str) -> str | None:
    """The key the user typed, or None when they closed the window."""
    dialog = key_dialog(title, question)
    try:
        return dialog.textValue() if dialog.exec() else None
    finally:
        dialog.setTextValue("")
        dialog.deleteLater()
