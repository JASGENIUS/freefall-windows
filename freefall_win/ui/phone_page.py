"""The page of the settings window for talking to Freefall from a phone: a switch, and the code to scan."""

from __future__ import annotations

from collections.abc import Callable

import segno
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from .. import phone_link, settings
from ..phone_link import LinkState
from ..words import COMPUTER
from . import theme
from .controls import PAGE_TITLE, ROW_SIDE, Card, Switch, heading, page_layout, soft

CODE = 236  # pixels
QUIET = 4  # squares of white a scanner needs around the code
LOOK_MS = 2000  # how often the page looks whether a phone is there
NOTE = 13

ABOUT = f"Hold a button on your phone and talk. Freefall does it on this {COMPUTER}, at home or away."
IS_OFF = f"Your phone reaches this {COMPUTER} through Tailscale, your own private network."
STARTING = "Opening the way for your phone ..."
WAITING = "Ready. No phone has the page open."
HERE = "Your phone is connected."
HOW = (
    f"It needs the Tailscale app, signed in to the same account as this {COMPUTER}.\n\n"
    "Put the page on your home screen, and you don't have to scan again."
)
CAREFUL = (
    f"Don't share this code. With it, your own devices can use this {COMPUTER}. "
    "Turning the switch off makes it worthless."
)


class Code(QWidget):
    """A QR code. Black on white in dark mode too: not every camera reads it the other way round."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(QSize(CODE, CODE))
        self.setAccessibleName("Code to scan with your phone")
        self.squares: tuple[bytes, ...] = ()

    def show_text(self, text: str) -> None:
        self.squares = tuple(map(bytes, segno.make(text, error="m", micro=False).matrix)) if text else ()
        self.update()

    def paintEvent(self, _event) -> None:
        if not self.squares:
            return
        painter = QPainter(self)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(theme.WHITE))
        painter.drawRoundedRect(QRectF(self.rect()), theme.CARD_RADIUS, theme.CARD_RADIUS)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        size = CODE // (len(self.squares) + 2 * QUIET)  # whole pixels: the squares have to be equal
        start = (CODE - size * len(self.squares)) // 2
        for y, row in enumerate(self.squares):
            for x, dark in enumerate(row):
                if dark:
                    painter.fillRect(start + x * size, start + y * size, size, size, QColor(theme.BLACK))


class PhonePage(QWidget):
    switched = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.is_here: Callable[[], bool] = lambda: False
        self._state = LinkState()
        self.switch = Switch("Talk from your phone")
        self.switch.clicked.connect(self.switched)
        self.note = soft(IS_OFF, NOTE)
        self.help_button = QPushButton("Open the page")
        self.help_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._state.page)))
        self.code = Code()

        layout = page_layout(self)
        layout.addWidget(heading("Phone", PAGE_TITLE))
        layout.addWidget(soft(ABOUT))
        layout.addSpacing(8)
        card = Card()
        card.add_row("Talk from your phone", self.switch, self.note)
        layout.addWidget(card)
        layout.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.scan = self._build_scan()
        layout.addWidget(self.scan)
        layout.addStretch(1)
        self._look = QTimer(self)
        self._look.setInterval(LOOK_MS)
        self._look.timeout.connect(self._show_note)
        self.show_link(LinkState())

    def _build_scan(self) -> Card:
        card = Card()
        row = QHBoxLayout()
        row.setContentsMargins(ROW_SIDE, ROW_SIDE, ROW_SIDE, ROW_SIDE)
        row.setSpacing(24)
        row.addWidget(self.code, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(12)
        words.addWidget(heading("Scan it with your phone's camera", 16))
        words.addWidget(soft(HOW))
        words.addStretch(1)
        words.addWidget(soft(CAREFUL, NOTE))
        row.addLayout(words, 1)
        card.add(row)
        return card

    def show_settings(self, current: settings.Settings) -> None:
        self.switch.setChecked(current.phone)
        if not current.phone:
            self.show_link(LinkState())

    def show_link(self, state: LinkState) -> None:
        self._state = state
        self.code.show_text(state.address)
        self.scan.setVisible(bool(state.address))
        self.help_button.setVisible(bool(state.page))
        self._show_note()

    def _show_note(self) -> None:
        match self._state.phase:
            case phone_link.OPEN:
                text = HERE if self.is_here() else WAITING
            case phone_link.STARTING:
                text = STARTING
            case phone_link.PROBLEM:
                text = self._state.problem
            case _:
                text = IS_OFF
        self.note.setText(text)

    def showEvent(self, event) -> None:
        self._look.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._look.stop()
        super().hideEvent(event)
