"""The parachute, and the other shapes the pointer can have. All of them are drawn around the spot they point at."""

from __future__ import annotations

import math
from itertools import pairwise
from typing import NamedTuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF

from .. import settings


class Cut(NamedTuple):
    """The build of a parachute, in parts of its height: how wide it is, and how far down its canopy comes."""

    width: float
    rim: float
    gores: int


OPEN = Cut(0.96, 0.56, 5)
POINTED = Cut(0.80, 0.46, 3)  # longer lines and a narrower canopy: they meet in a sharp tip


class Silk(NamedTuple):
    """The colours of one parachute. `line` stands out against `main`, so that it can be seen on any wallpaper."""

    main: str
    other: str
    line: str


SILKS = {
    "white": Silk("#FFFFFF", "#CFCFCF", "#1B1B1B"),
    "black": Silk("#1B1B1B", "#565656", "#FFFFFF"),
    "orange": Silk("#FF7A1A", "#FFFFFF", "#1B1B1B"),
    "yellow": Silk("#FFC800", "#FFFFFF", "#1B1B1B"),
    "red": Silk("#E5484D", "#FFFFFF", "#1B1B1B"),
    "pink": Silk("#F472B6", "#FFFFFF", "#1B1B1B"),
    "green": Silk("#2FA66A", "#FFFFFF", "#1B1B1B"),
}
SMALL_GORES = 3  # more of them are a blur below SMALL pixels
SMALL = 24
SCALLOP = 0.075  # how deep the edge of the canopy waves, as part of the height
ARROW = ((0, 0), (0, 20), (5.5, 15), (9.5, 23.5), (13, 22), (9, 13.8), (15.5, 13.8))
ARROW_HEIGHT = 23.5
DOT, DOT_RING = 3.0, 8.0


def _from_the_top(path: QPainterPath, apex: QPointF, x: float, rim: float) -> None:
    """The seam from the top of the canopy down to its edge at `x`."""
    path.moveTo(apex)
    path.cubicTo(
        QPointF(apex.x() + (x - apex.x()) * 0.62, apex.y()),
        QPointF(x, apex.y() + (rim - apex.y()) * 0.4),
        QPointF(x, rim),
    )


def _gore(apex: QPointF, left: float, right: float, rim: float, wave: float) -> QPainterPath:
    path = QPainterPath()
    _from_the_top(path, apex, left, rim)
    path.quadTo(QPointF((left + right) / 2, rim - 2 * wave), QPointF(right, rim))
    back = QPainterPath()
    _from_the_top(back, apex, right, rim)
    path.connectPath(back.toReversed())
    path.closeSubpath()
    return path


def draw_parachute(
    painter: QPainter, foot: QPointF, height: float, silk: Silk, *, halo: bool = True, cut: Cut = OPEN
) -> None:
    """An open parachute, `height` tall, whose lines meet at `foot`."""
    gores = SMALL_GORES if height < SMALL else cut.gores
    apex, rim = QPointF(foot.x(), foot.y() - height), foot.y() - height * (1 - cut.rim)
    left, step = foot.x() - cut.width * height / 2, cut.width * height / gores
    seams = [left + n * step for n in range(gores + 1)]
    pieces = [_gore(apex, a, b, rim, SCALLOP * height) for a, b in pairwise(seams)]
    canopy = QPainterPath()
    for piece in pieces:
        canopy = canopy.united(piece)
    lines = QPainterPath()
    for x in (seams[0], seams[gores // 2], seams[gores // 2 + 1], seams[-1]):
        lines.moveTo(x, rim)
        lines.lineTo(foot)
    thin = max(1.0, height / 32)
    core = _against(silk.line) if halo else QColor(silk.main)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if halo:  # an edge of the opposite kind: one of the two is seen on any wallpaper
        painter.setPen(_pen(QColor(silk.line), thin * 3.0))
        painter.drawPath(lines)
        painter.drawPath(canopy)
    painter.setPen(_pen(core, thin * 1.1))
    painter.drawPath(lines)
    painter.setPen(Qt.PenStyle.NoPen)
    for n, piece in enumerate(pieces):
        painter.setBrush(QColor(silk.other if n % 2 else silk.main))
        painter.drawPath(piece)


def _against(line: str) -> QColor:
    return QColor("#1B1B1B" if line == "#FFFFFF" else "#FFFFFF")


def _pen(colour: QColor, width: float) -> QPen:
    return QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)


def _draw_arrow(painter: QPainter, tip: QPointF, silk: Silk, size: float) -> None:
    shape = QPolygonF([tip + QPointF(x, y) * size for x, y in ARROW])
    painter.setPen(_pen(QColor(silk.line), 2.2 * size))
    painter.setBrush(QColor(silk.main))
    painter.drawPolygon(shape)


def _draw_dot(painter: QPainter, tip: QPointF, silk: Silk, size: float) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for colour, width in ((QColor(silk.line), 5.4), (QColor(silk.main), 2.8)):
        painter.setPen(_pen(colour, width * size))
        painter.drawEllipse(tip, DOT_RING * size, DOT_RING * size)
    painter.setPen(_pen(QColor(silk.line), 1.4 * size))
    painter.setBrush(QColor(silk.main))
    painter.drawEllipse(tip, DOT * size, DOT * size)


class Around(NamedTuple):
    """How far a shape reaches from the spot it points at, and where its tag goes."""

    left: float
    above: float
    below: float
    tag: tuple[float, float]


PARACHUTE_HEIGHT = 30.0
TILT = 145.0  # degrees from upright: the lines meet at the top left, like the tip of an arrow, the canopy trails
CANOPY_WAY = (math.sin(math.radians(TILT)), -math.cos(math.radians(TILT)))  # from the tip to the canopy
REACH = {
    "parachute": Around(16, 16, 36, (27.0, 21.0)),
    "arrow": Around(16, 16, 26, (16.0, 21.0)),
    "dot": Around(16, 16, 16, (15.0, 9.0)),
}


def draw_pointer(painter: QPainter, tip: QPointF, shape: str, colour: str, size: float = 1.0) -> None:
    silk = SILKS.get(colour, SILKS[settings.DEFAULT_POINTER_COLOUR])
    if shape == "arrow":
        _draw_arrow(painter, tip, silk, size)
    elif shape == "dot":
        _draw_dot(painter, tip, silk, size)
    else:
        painter.save()
        painter.translate(tip)
        painter.rotate(TILT)
        draw_parachute(painter, QPointF(0, 0), PARACHUTE_HEIGHT * size, silk, cut=POINTED)
        painter.restore()


def middle_of(shape: str, box: QRectF, size: float = 1.0) -> QPointF:
    """Where the tip has to be for the whole shape to sit in the middle of `box`."""
    centre = box.center()
    if shape == "arrow":
        return centre - QPointF(15.5 / 2, ARROW_HEIGHT / 2) * size
    if shape == "dot":
        return centre
    return centre - QPointF(*CANOPY_WAY) * (PARACHUTE_HEIGHT / 2 * size)
