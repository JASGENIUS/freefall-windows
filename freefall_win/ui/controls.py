"""The pieces the settings pages are put together from: groups of rows, and a switch."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QLayout, QVBoxLayout, QWidget

from ..system import desk
from . import theme

SWITCH = QSize(40, 22)
SWITCH_MS = 110
ROW_SIDE, ROW_TOP = 16, 11
PAGE_SIDE, PAGE_TOP = 32, 26
PAGE_TITLE = 24  # pixels


def soft(text: str = "", pixels: float = 14) -> QLabel:
    """A line of explanation."""
    label = QLabel(text)
    label.setFont(theme.text_font(pixels))
    label.setWordWrap(True)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


def heading(text: str = "", pixels: float = 14) -> QLabel:
    label = QLabel(text)
    label.setFont(theme.title_font(pixels))
    return label


class Switch(QCheckBox):
    """On or off. Its name is in the row it stands in, and is read out from here."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setAccessibleName(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(SWITCH_MS)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(lambda _value: self.update())
        self._at = 0.0
        self.toggled.connect(self._move)

    def sizeHint(self) -> QSize:
        return SWITCH

    def minimumSizeHint(self) -> QSize:
        return SWITCH

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def _move(self, on: bool) -> None:
        start, self._at = self._knob, 1.0 if on else 0.0
        self._slide.stop()
        if self.isVisible() and desk.animations_on():
            self._slide.setStartValue(start)
            self._slide.setEndValue(self._at)
            self._slide.start()
        self.update()

    @property
    def _knob(self) -> float:
        running = self._slide.state() == QVariantAnimation.State.Running
        return float(self._slide.currentValue()) if running else self._at

    def paintEvent(self, _event) -> None:
        greys = theme.shade()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(1, 1, SWITCH.width() - 2, SWITCH.height() - 2)
        on = self.isChecked()
        painter.setPen(QPen(QColor(greys.ink if on or self.hasFocus() else greys.edge), 1.5))
        painter.setBrush(QColor(greys.ink) if on else Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        size = 12.0
        x = box.left() + 4 + self._knob * (box.width() - size - 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(greys.on_ink if on else greys.edge))
        painter.drawEllipse(QRectF(x, box.center().y() - size / 2, size, size))


class Card(QFrame):
    """A group of rows with a line between them."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("card")
        self._rows = QVBoxLayout(self)
        self._rows.setContentsMargins(1, 1, 1, 1)
        self._rows.setSpacing(0)

    def add(self, content: QWidget | QLayout) -> None:
        if self._rows.count():
            line = QFrame()
            line.setObjectName("divider")
            line.setFixedHeight(1)
            self._rows.addWidget(line)
        if isinstance(content, QLayout):
            self._rows.addLayout(content)
        else:
            self._rows.addWidget(content)

    def add_row(self, title: str, control: QWidget | QLayout, note: str | QLabel = "") -> None:
        """What it is and what it does on the left, the control on the right."""
        row = QHBoxLayout()
        row.setContentsMargins(ROW_SIDE, ROW_TOP, ROW_SIDE, ROW_TOP)
        row.setSpacing(20)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(QLabel(title))
        if note:
            words.addWidget(note if isinstance(note, QLabel) else soft(note, 13))
        row.addLayout(words, 1)
        if isinstance(control, QLayout):
            row.addLayout(control)
        else:
            row.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self.add(row)


def page_layout(page: QWidget) -> QVBoxLayout:
    page.setObjectName("page")
    page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(PAGE_SIDE, PAGE_TOP, PAGE_SIDE, PAGE_TOP)
    layout.setSpacing(8)
    return layout
