"""The pointer Freefall shows while it works, so the user can follow along.

It appears where the mouse is when a request starts, glides to wherever a step
points, and its tag names the step in a word or two ("Typing", "Ctrl+L"). It is
a small window of its own: clicks pass through it, and it is hidden from screen
capture, so the planner never sees it and it never covers a target.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .. import win32
from . import theme

HEIGHT = 62
MAX_TAG_CHARS = 22
HOTSPOT = 16.0  # the arrow's tip, in from the window's top-left: room for the ring around it
GLIDE_MS = 80
RING_MS = 420
LINGER_MS = 1200  # how long it stays after the task ends
NAME = "Freefall"
VERB_TAGS = {"click": "Click", "double": "Double-click", "drag": "Drag", "scroll": "Scroll", "type": "Typing"}
ARROW = ((0, 0), (0, 20), (5.5, 15), (9.5, 23.5), (13, 22), (9, 13.8), (15.5, 13.8))
RING_START, RING_GROWTH = 4.0, 11.0
TAG_OFFSET = QPointF(16, 21)
TAG_HEIGHT, TAG_PADDING, TAG_RADIUS = 21.0, 8.0, 4.0


def step_tag(line: str) -> str | None:
    """A word or two for one command line, or None to leave the tag as it is.
    Never the text being typed."""
    verb, _, rest = line.strip().partition(" ")
    if verb == "press" and rest.strip():
        keys = "+".join(key.capitalize() for key in rest.split()[0].split("+"))
        return keys[:MAX_TAG_CHARS]
    return VERB_TAGS.get(verb)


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
        self._linger = QTimer(self)
        self._linger.setSingleShot(True)
        self._linger.timeout.connect(self.hide)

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
        self.setFixedSize(QSize(int(HOTSPOT + TAG_OFFSET.x() + self._tag_width() + HOTSPOT), HEIGHT))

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

    def _place(self) -> None:
        inset = HOTSPOT * self.devicePixelRatioF()
        x, y = round(self.tip[0] - inset), round(self.tip[1] - inset)
        if win32.IS_WINDOWS:
            win32.move_window(int(self.winId()), x, y)  # desktop pixels, whatever the display's scaling
        else:
            self.move(x, y)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tip = QPointF(HOTSPOT, HOTSPOT)
        blue = QColor(theme.BLUE)
        if self._ring.state() == QVariantAnimation.State.Running:
            progress = float(self._ring.currentValue())
            ring = QColor(blue)
            ring.setAlphaF(0.85 * (1.0 - progress))
            painter.setPen(QPen(ring, 2.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            radius = RING_START + RING_GROWTH * progress
            painter.drawEllipse(tip, radius, radius)
        outline = QPen(QColor(theme.WHITE), 1.6)
        outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(outline)
        painter.setBrush(blue)
        painter.drawPolygon(QPolygonF([tip + QPointF(dx, dy) for dx, dy in ARROW]))
        tag = QRectF(tip + TAG_OFFSET, QSize(int(self._tag_width()), int(TAG_HEIGHT)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(tag, TAG_RADIUS, TAG_RADIUS)
        painter.setPen(QColor(theme.WHITE))
        painter.setFont(self._font)
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, self.tag)
