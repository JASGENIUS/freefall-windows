"""Freefall in the notch of a MacBook: where the notch is, the black shape that grows out of it, and what sits beside it.

The bar, the card and the listening sign stay windows of their own. Behind them is one shape for all three, which goes
from the size of one to the size of the next and back into the notch. At rest there is no window at all."""

from __future__ import annotations

from typing import NamedTuple

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from ..system import desk
from . import theme

GROW_MS = 260
MENU_BAR_REACH = 60  # how far below the top of the screen the room for windows may start, on a screen with a notch
SHADOW_STRENGTH = 13
SHADOW_FROM = 14.0  # the shadow starts below the edge of the screen, or it would be a smudge on the menu bar
ROOM = (theme.PROMPT_WIDTH + 2 * theme.SHADOW, 480)  # of the window with the shape: enough for nearly every answer


def notch_on(area: QRect) -> QRectF | None:
    """The notch of the screen whose room for windows is `area`."""
    for left, top, width, height in desk.notches():
        across = area.left() <= left and left + width <= area.left() + area.width()
        if across and -1 <= area.top() - top <= MENU_BAR_REACH:
            return QRectF(left, top, width, height)
    return None


class Size(NamedTuple):
    """Of the black shape. It curves out where it leaves the edge of the screen (`flare`) and in at the bottom."""

    width: float
    height: float
    radius: float
    flare: float

    @staticmethod
    def of(width: float, height: float, notch: QRectF) -> Size:
        low = height <= notch.height() + 1
        return Size(width, height, *((theme.LOW_RADIUS, theme.LOW_FLARE) if low else (theme.TALL_RADIUS, theme.FLARE)))

    def towards(self, other: Size, part: float) -> Size:
        return Size(*(mine + (its - mine) * part for mine, its in zip(self, other, strict=True)))


def outline(middle: float, size: Size) -> QPainterPath:
    """The shape, hanging from the top edge around `middle`."""
    width, height, radius, flare = size
    left, right, pull = middle - width / 2, middle + width / 2, 0.45
    path = QPainterPath(QPointF(left - flare, 0))
    path.cubicTo(QPointF(left - flare * pull, 0), QPointF(left, flare * pull), QPointF(left, flare))
    path.lineTo(left, height - radius)
    path.cubicTo(
        QPointF(left, height - radius * pull), QPointF(left + radius * pull, height), QPointF(left + radius, height)
    )
    path.lineTo(right - radius, height)
    path.cubicTo(
        QPointF(right - radius * pull, height), QPointF(right, height - radius * pull), QPointF(right, height - radius)
    )
    path.lineTo(right, flare)
    path.cubicTo(QPointF(right, flare * pull), QPointF(right + flare * pull, 0), QPointF(right + flare, 0))
    path.closeSubpath()
    return path


class Shape(QWidget):
    """The black shape. Whoever shows something in the notch holds it, and the last one says how big it is."""

    _shared: Shape | None = None

    @classmethod
    def shared(cls) -> Shape:
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def __init__(self) -> None:
        super().__init__(None)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags | Qt.WindowType.NoDropShadowWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._held: dict[QWidget, tuple[QRectF, Size]] = {}  # the newest last
        self._notch = QRectF()
        self.size_now = self._from = self._to = Size(0, 0, 0, 0)
        self._grow = QVariantAnimation(self)
        self._grow.setDuration(GROW_MS)
        self._grow.setStartValue(0.0)
        self._grow.setEndValue(1.0)
        self._grow.setEasingCurve(QEasingCurve.Type.OutQuart)
        self._grow.valueChanged.connect(self._step)
        self._grow.finished.connect(self._arrived)

    @property
    def growing(self) -> bool:
        return self._grow.state() == QVariantAnimation.State.Running

    def hold(self, who: QWidget, notch: QRectF, size: Size) -> None:
        """Be as big as `who` is, from now until it lets go."""
        if self._held.get(who) == (notch, size) and next(reversed(self._held)) is who:
            return
        self._held.pop(who, None)
        self._held[who] = (notch, size)
        self._follow()

    def let_go(self, who: QWidget) -> None:
        if self._held.pop(who, None) is not None:
            self._follow()

    def _follow(self) -> None:
        if self._held:
            notch, size = next(reversed(self._held.values()))
        else:
            notch, size = self._notch, _of_the_notch(self._notch)
        if not self.isVisible() or notch != self._notch:
            self._notch, self.size_now = notch, _of_the_notch(notch)
        self._make_room(size)
        self._from, self._to = self.size_now, size
        if not self.isVisible():
            self.show()
            desk.hide_from_capture(int(self.winId()))
            desk.set_click_through(int(self.winId()), True)
        self._grow.stop()
        if desk.animations_on():
            self._grow.start()
        else:
            self._step(1.0)
            self._arrived()

    def _make_room(self, size: Size) -> None:
        """The window stays the same while the shape grows in it: a window that changes its size flickers."""
        width = max(ROOM[0], round(size.width) + 2 * theme.SHADOW)
        height = max(ROOM[1], round(size.height) + theme.SHADOW, self.height() if self.isVisible() else 0)
        left = round(self._notch.center().x() - width / 2)
        self.setGeometry(left, round(self._notch.y()), width, height)

    def _step(self, part: float) -> None:
        before = self.size_now
        self.size_now = self._from.towards(self._to, part)
        self.update(self._reach(before).united(self._reach(self.size_now)))

    def _arrived(self) -> None:
        if not self._held:
            self.hide()

    def _middle(self) -> float:
        return self._notch.center().x() - self.x()

    def _reach(self, size: Size) -> QRect:
        """All that is drawn for a shape of that size."""
        wide = size.width + 2 * theme.SHADOW
        return QRectF(self._middle() - wide / 2, 0, wide, size.height + theme.SHADOW).toAlignedRect()

    def paintEvent(self, _event) -> None:
        size, middle = self.size_now, self._middle()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        below = QRectF(middle - size.width / 2, SHADOW_FROM, size.width, size.height - SHADOW_FROM)
        out = min(1.0, max(0.0, (size.height - self._notch.height()) / 40))
        for reach in range(theme.SHADOW - 2, 0, -1) if out else ():
            strength = SHADOW_STRENGTH * out * (1 - reach / (theme.SHADOW - 1)) ** 2
            painter.setBrush(QColor(0, 0, 0, max(1, round(strength))))
            painter.drawRoundedRect(below.adjusted(-reach, 0, reach, reach), size.radius + reach, size.radius + reach)
        painter.setBrush(QColor(theme.NOTCH.card))
        painter.drawPath(outline(middle, size))


def _of_the_notch(notch: QRectF) -> Size:
    return Size(notch.width(), notch.height(), theme.NOTCH_RADIUS, theme.NOTCH_FLARE)


class SoundBars(QWidget):
    """Five small bars: the microphone is open. They move with what it hears, when somebody says how loud that is."""

    TALLEST = (6.0, 13.0, 9.0, 15.0, 7.0)
    WIDTH, PITCH, LOWEST = 3.0, 5.0, 3.0

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(round(len(self.TALLEST) * self.PITCH), round(max(self.TALLEST)))
        self.level, self._ink = 1.0, QColor(theme.NOTCH.ink)

    def show_level(self, level: float, ink: str = theme.NOTCH.ink) -> None:
        """`level` from 0, silence, to 1."""
        level = round(min(1.0, max(0.0, level)), 1)
        if (level, QColor(ink)) != (self.level, self._ink):
            self.level, self._ink = level, QColor(ink)
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._ink)
        for n, tallest in enumerate(self.TALLEST):
            high = self.LOWEST + (tallest - self.LOWEST) * self.level
            bar = QRectF(n * self.PITCH + self.PITCH - self.WIDTH, (self.height() - high) / 2, self.WIDTH, high)
            painter.drawRoundedRect(bar, self.WIDTH / 2, self.WIDTH / 2)


class Ears(QWidget):
    """The strip beside the notch: the parachute and a word or two on the left, how it is going on the right."""

    BESIDE = 7
    LOW_SIDE, SIDE = 12, 17  # from the end of the shape to what is on it

    def __init__(self, chute: QWidget, marks: QWidget) -> None:
        super().__init__()
        self.chute, self.marks, self.bars = chute, marks, SoundBars()
        self.title, self.note = _words(14, QFont.Weight.DemiBold), _words(12.5, QFont.Weight.Medium, "soft")
        self._notch = QRectF()
        self.row = QHBoxLayout(self)
        self.row.setSpacing(self.BESIDE)
        for part in (chute, self.title):
            self.row.addWidget(part)
        self.row.addStretch(1)
        for part in (marks, self.bars, self.note):
            self.row.addWidget(part)
            part.hide()
        self.hide()

    def sit(self, notch: QRectF, *, low: bool) -> None:
        self._notch = notch
        self.setFixedHeight(round(notch.height()))
        side = self.LOW_SIDE if low else self.SIDE
        self.row.setContentsMargins(side, 0, side, 0)

    def room(self, width: int) -> int:
        """From the parachute to where the notch begins, on a panel that is `width` wide."""
        begins = self.SIDE + self.chute.width() + self.BESIDE
        return int((width - self._notch.width()) / 2 - begins - self.BESIDE)

    def fits(self, words: str, width: int) -> bool:
        return self.title.fontMetrics().horizontalAdvance(words) <= self.room(width)

    def show_only(self, *parts: QWidget) -> None:
        """Which of the words, marks, bars and note are there."""
        for part in (self.title, self.marks, self.bars, self.note):
            part.setVisible(part in parts)


def _words(pixels: float, weight: QFont.Weight, name: str = "") -> QLabel:
    label = QLabel()
    label.setObjectName(name)
    label.setFont(theme.text_font(pixels, weight))
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label
