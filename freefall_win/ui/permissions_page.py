"""The page of the settings window that says what macOS lets Freefall do. Only there on a Mac."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPushButton, QWidget

from ..mac_permissions import ALL, Permission
from .controls import PAGE_TITLE, Card, heading, page_layout, soft

LOOK_AGAIN_MS = 1000  # the user says yes in another window
ABOUT = "macOS asks before a program may see your screen or use your mouse. Allow these once and they stay."


class PermissionsPage(QWidget):
    def __init__(self, permissions: Sequence[Permission] = ALL) -> None:
        super().__init__()
        self._permissions = permissions
        self.buttons: list[QPushButton] = []
        layout = page_layout(self)
        layout.addWidget(heading("Permissions", PAGE_TITLE))
        layout.addWidget(soft(ABOUT))
        card = Card()
        for permission in permissions:
            button = QPushButton()
            button.setAccessibleName(f"Allow {permission.name}")
            button.clicked.connect(lambda _checked=False, ask=permission.ask: ask())
            card.add_row(permission.name, button, permission.why)
            self.buttons.append(button)
        layout.addSpacing(10)
        layout.addWidget(card)
        layout.addStretch(1)
        self._timer = QTimer(self)
        self._timer.setInterval(LOOK_AGAIN_MS)
        self._timer.timeout.connect(self.look)

    def look(self) -> None:
        for permission, button in zip(self._permissions, self.buttons, strict=True):
            allowed = permission.allowed()
            button.setText("Allowed" if allowed else "Allow...")
            button.setEnabled(not allowed)

    def showEvent(self, event) -> None:
        self.look()
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)
