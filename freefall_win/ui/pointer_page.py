"""The page of the settings window where the user picks Freefall's own pointer."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import settings
from . import theme
from .controls import PAGE_TITLE, ROW_SIDE, Card, heading, page_layout, soft
from .parachute import SILKS, draw_pointer, middle_of

# Something light, something dark and something loud, as a desktop may be.
WALLPAPERS = (("#F4F1EC", "#DAD5CB"), ("#23262B", "#0F1012"), ("#F29E6D", "#5C4B8A"))
PREVIEW_HEIGHT = 150
PREVIEW_SIZE = 2.0
TILE = QSize(120, 92)
SWATCH = 30


class Preview(QWidget):
    """The pointer over three desktops."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(PREVIEW_HEIGHT)
        self.shape, self.colour = settings.DEFAULT_POINTER, settings.DEFAULT_POINTER_COLOUR

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()), theme.CARD_RADIUS, theme.CARD_RADIUS)
        painter.setClipPath(frame)
        wide = self.width() / len(WALLPAPERS)
        for n, (above, below) in enumerate(WALLPAPERS):
            desktop = QRectF(n * wide, 0, wide + 1, self.height())
            sky = QLinearGradient(desktop.topLeft(), desktop.bottomRight())
            sky.setColorAt(0, QColor(above))
            sky.setColorAt(1, QColor(below))
            painter.fillRect(desktop, sky)
            tip = middle_of(self.shape, desktop, PREVIEW_SIZE)
            draw_pointer(painter, tip, self.shape, self.colour, PREVIEW_SIZE)


class Choice(QAbstractButton):
    """One of several, with a frame around the one that is picked."""

    def __init__(self, value: str, name: str, size: QSize) -> None:
        super().__init__()
        self.value = value
        self.setCheckable(True)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setFixedSize(size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def _frame(self) -> QPen | Qt.PenStyle:
        greys = theme.shade()
        if self.isChecked():
            return QPen(QColor(greys.ink), 2.0)
        return QPen(QColor(greys.edge if self.underMouse() or self.hasFocus() else greys.line), 1.0)


class ShapeTile(Choice):
    colour = settings.DEFAULT_POINTER_COLOUR

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self._frame())
        painter.setBrush(QColor(theme.shade().window))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
        draw_pointer(painter, middle_of(self.value, QRectF(self.rect())), self.value, self.colour)


class Swatch(Choice):
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        middle, radius = QPointF(self.rect().center()) + QPointF(0.5, 0.5), SWATCH / 2 - 1
        if self.isChecked() or self.hasFocus():
            painter.setPen(self._frame())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(middle, radius, radius)
        painter.setPen(QPen(QColor(theme.shade().edge), 1.0))
        painter.setBrush(QColor(SILKS[self.value].main))
        painter.drawEllipse(middle, radius - 4, radius - 4)


class PointerPage(QWidget):
    chosen = Signal(str, str)  # (shape, colour)

    def __init__(self) -> None:
        super().__init__()
        self.preview = Preview()
        self.shapes = {name: ShapeTile(name, title, TILE) for name, title in settings.POINTERS.items()}
        size = QSize(SWATCH, SWATCH)
        self.colours = {name: Swatch(name, name.capitalize(), size) for name in settings.POINTER_COLOURS}
        for choices in (self.shapes, self.colours):
            group = QButtonGroup(self)
            for button in choices.values():
                group.addButton(button)
                button.clicked.connect(self._pick)

        layout = page_layout(self)
        layout.addWidget(heading("Pointer", PAGE_TITLE))
        layout.addWidget(soft("What Freefall points with while it works. Your own mouse pointer stays as it is."))
        layout.addSpacing(8)
        layout.addWidget(self.preview)
        layout.addSpacing(8)
        card = Card()
        card.add(self._shape_row())
        swatches = QHBoxLayout()
        swatches.setSpacing(6)
        for button in self.colours.values():
            swatches.addWidget(button)
        card.add_row("Colour", swatches)
        layout.addWidget(card)
        layout.addStretch(1)

    def _shape_row(self) -> QVBoxLayout:
        row = QVBoxLayout()
        row.setContentsMargins(ROW_SIDE, 14, ROW_SIDE, 12)
        row.setSpacing(10)
        row.addWidget(QLabel("Shape"))
        tiles = QGridLayout()
        tiles.setHorizontalSpacing(12)
        tiles.setVerticalSpacing(4)
        for column, (name, tile) in enumerate(self.shapes.items()):
            title = soft(settings.POINTERS[name], 13)
            title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            tiles.addWidget(tile, 0, column)
            tiles.addWidget(title, 1, column)
        tiles.setColumnStretch(len(self.shapes), 1)
        row.addLayout(tiles)
        return row

    def show_settings(self, current: settings.Settings) -> None:
        self.shapes[current.pointer].setChecked(True)
        self.colours[current.pointer_colour].setChecked(True)
        for tile in self.shapes.values():
            tile.colour = current.pointer_colour
            tile.update()
        self.preview.shape, self.preview.colour = current.pointer, current.pointer_colour
        self.preview.update()

    def _pick(self) -> None:
        shape = next(name for name, button in self.shapes.items() if button.isChecked())
        colour = next(name for name, button in self.colours.items() if button.isChecked())
        self.chosen.emit(shape, colour)
