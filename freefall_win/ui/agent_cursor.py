"""The pointer Freefall shows while it works, so the user can follow along.

It appears where the mouse is when a request starts, glides to wherever a step
points, and its tag names the step in a word or two ("Typing", "Ctrl+L"). It is
a small window of its own: clicks pass through it, and it is hidden from screen
capture, so the planner never sees it and it never covers a target. The user picks
its shape and colour. The parachute points with the spot where its lines meet, and its
canopy swings behind.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, QSizeF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import settings, win32
from . import theme
from .parachute import CANOPY_WAY, REACH, SILKS, draw_pointer

MAX_TAG_CHARS = 22
GLIDE_MS = 80
RING_MS = 420
SWAY_MS = 900
MAX_LEAN = 16.0  # degrees
LEAN_PIXELS = 300.0  # a glide of this many or more leans it all the way
SWINGS = 1.5
LINGER_MS = 1200  # how long it stays after the task ends
NAME = "Freefall"
VERB_TAGS = {"click": "Click", "double": "Double-click", "drag": "Drag", "scroll": "Scroll", "type": "Typing"}
RING_START, RING_GROWTH = 4.0, 11.0
TAG_HEIGHT, TAG_PADDING, TAG_RADIUS, TAG_MARGIN = 22.0, 9.0, 11.0, 3.0


def step_tag(line: str) -> str | None:
    """A word or two for one command line, or None to leave the tag as it is.
    Never the text being typed."""
    verb, _, rest = line.strip().partition(" ")
    if verb == "press" and rest.strip():
        keys = "+".join(key.capitalize() for key in rest.split()[0].split("+"))
        return keys[:MAX_TAG_CHARS]
    return VERB_TAGS.get(verb)


def _trailing(right: float, down: float) -> float:
    """How far the canopy swings when the tip moves this far: it stays behind."""
    across = right * CANOPY_WAY[1] - down * CANOPY_WAY[0]
    return MAX_LEAN * max(-1.0, min(1.0, across / LEAN_PIXELS))


class AgentCursor(QWidget):
    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tip: tuple[float, float] | None = None  # where the arrow points, in desktop pixels
        self.tag = NAME
        self.shape, self.colour = settings.DEFAULT_POINTER, settings.DEFAULT_POINTER_COLOUR
        self._lean = 0.0  # degrees, clockwise
        self._font = theme.text_font(12, theme.QFont.Weight.DemiBold)
        self._fit()
        self._capture_hidden = False
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(GLIDE_MS)
        self._glide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._glide.valueChanged.connect(self._glided)
        self._glide.finished.connect(self._ring_out)
        self._ring = QVariantAnimation(self)
        self._ring.setDuration(RING_MS)
        self._ring.setStartValue(0.0)
        self._ring.setEndValue(1.0)
        self._ring.valueChanged.connect(lambda _value: self.update())
        self._ring.finished.connect(self.update)
        self._sway = QVariantAnimation(self)
        self._sway.setDuration(SWAY_MS)
        self._sway.setStartValue(0.0)
        self._sway.setEndValue(1.0)
        self._sway.valueChanged.connect(lambda _value: self.update())
        self._sway.finished.connect(self._hang_still)
        self._linger = QTimer(self)
        self._linger.setSingleShot(True)
        self._linger.timeout.connect(self.hide)

    def wear(self, shape: str, colour: str) -> None:
        """The shape and colour the user picked."""
        if (shape, colour) != (self.shape, self.colour):
            self.shape, self.colour = shape, colour
            self._fit()
            if self.tip is not None:
                self._place()
            self.update()

    def point_at(self, x: float, y: float) -> None:
        """Glide to a desktop pixel (or appear there, when not on screen yet)."""
        self._linger.stop()
        self._glide.stop()
        if not self.isVisible() or self.tip is None:
            self.tip = (x, y)
            self._place()
            self.show()
            self._place()  # a window that was never shown ignores the first move
            self._ring_out()
            return
        if self.shape == "parachute" and win32.animations_on():
            self._sway.stop()
            self._lean = _trailing(x - self.tip[0], y - self.tip[1])
        self._glide.setStartValue(QPointF(*self.tip))
        self._glide.setEndValue(QPointF(x, y))
        self._glide.start()

    def say(self, text: str) -> None:
        """Change the tag beside the arrow."""
        text = text.strip()[:MAX_TAG_CHARS] or NAME
        if text != self.tag:
            self.tag = text
            self._fit()
            self.update()

    def _tag_width(self) -> float:
        return QFontMetricsF(self._font).horizontalAdvance(self.tag) + 2 * TAG_PADDING

    def _fit(self) -> None:
        reach = REACH[self.shape]
        width = reach.left + max(reach.left, reach.tag[0] + self._tag_width() + TAG_MARGIN)
        height = reach.above + max(reach.below, reach.tag[1] + TAG_HEIGHT + TAG_MARGIN)
        self.setFixedSize(QSize(math.ceil(width), math.ceil(height)))

    def retire(self) -> None:
        """The task is over: stay a moment, then go."""
        if self.isVisible():
            self._linger.start(LINGER_MS)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if win32.IS_WINDOWS:
            hwnd = int(self.winId())
            win32.set_click_through(hwnd, True)
            if not self._capture_hidden:
                self._capture_hidden = win32.hide_from_capture(hwnd)

    def _glided(self, value: QPointF) -> None:
        self.tip = (value.x(), value.y())
        self._place()

    def _ring_out(self) -> None:
        self._ring.stop()
        self._ring.start()
        if self._lean:
            self._sway.start()

    def _hang_still(self) -> None:
        self._lean = 0.0
        self.update()

    @property
    def angle(self) -> float:
        """How far it leans now: over while it moves, then to and fro until it hangs still."""
        if self._sway.state() != QVariantAnimation.State.Running:
            return self._lean
        part = float(self._sway.currentValue())
        return self._lean * math.cos(2 * math.pi * SWINGS * part) * (1 - part) ** 2

    def _place(self) -> None:
        reach, scale = REACH[self.shape], self.devicePixelRatioF()
        x, y = round(self.tip[0] - reach.left * scale), round(self.tip[1] - reach.above * scale)
        if win32.IS_WINDOWS:
            win32.move_window(int(self.winId()), x, y)  # desktop pixels, whatever the display's scaling
        else:
            self.move(x, y)

    def hideEvent(self, event) -> None:
        for moving in (self._glide, self._ring, self._sway):
            moving.stop()
        self._lean = 0.0
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        reach, silk = REACH[self.shape], SILKS[self.colour]
        tip = QPointF(reach.left, reach.above)
        if self._ring.state() == QVariantAnimation.State.Running:
            progress = float(self._ring.currentValue())
            radius = RING_START + RING_GROWTH * progress
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for name, width in ((silk.line, 3.4), (silk.main, 1.8)):  # two, to be seen on any wallpaper
                ring = QColor(name)
                ring.setAlphaF(0.85 * (1.0 - progress))
                painter.setPen(QPen(ring, width))
                painter.drawEllipse(tip, radius, radius)
        painter.save()
        painter.translate(tip)
        painter.rotate(self.angle)
        draw_pointer(painter, QPointF(0, 0), self.shape, self.colour)
        painter.restore()
        tag = QRectF(tip + QPointF(*reach.tag), QSizeF(self._tag_width(), TAG_HEIGHT))
        painter.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        painter.setBrush(QColor(theme.BLACK))
        painter.drawRoundedRect(tag, TAG_RADIUS, TAG_RADIUS)
        painter.setPen(QColor(theme.WHITE))
        painter.setFont(self._font)
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, self.tag)
