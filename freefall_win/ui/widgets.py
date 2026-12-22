"""Small shared pieces: the state orb, the floating panel, the app icon."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QVBoxLayout, QWidget

from .. import win32
from . import theme

ORB_SIZE = 22
ORB_CORE = 4.6
PULSE_MS = 1300
ICON_SIZE = 64


class Orb(QWidget):
    """A dot that shows the state: its colour is the tone, and it breathes while busy."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedSize(ORB_SIZE, ORB_SIZE)
        self._colour = theme.colour("idle")
        self._phase = 0.0
        self._pulse = QVariantAnimation(self)
        self._pulse.setStartValue(0.0)
        self._pulse.setEndValue(1.0)
        self._pulse.setDuration(PULSE_MS)
        self._pulse.setLoopCount(-1)
        self._pulse.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._pulse.valueChanged.connect(self._on_phase)

    def set_tone(self, tone: str, pulsing: bool) -> None:
        self._colour = theme.colour(tone)
        if pulsing and self._pulse.state() != QVariantAnimation.State.Running:
            self._pulse.start()
        elif not pulsing:
            self._pulse.stop()
            self._phase = 0.0
        self.update()

    def _on_phase(self, value: float) -> None:
        # 0..1..0 over one loop, so the glow swells and settles.
        self._phase = 1.0 - abs(2.0 * value - 1.0)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = QPointF(self.width() / 2, self.height() / 2)
        glow_radius = ORB_CORE + 3.0 + 4.0 * self._phase
        glow = QRadialGradient(centre, glow_radius)
        inner = QColor(self._colour)
        inner.setAlphaF(0.20 + 0.30 * self._phase)
        outer = QColor(self._colour)
        outer.setAlphaF(0.0)
        glow.setColorAt(0.0, inner)
        glow.setColorAt(1.0, outer)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(centre, glow_radius, glow_radius)
        painter.setBrush(self._colour)
        painter.drawEllipse(centre, ORB_CORE, ORB_CORE)


class FloatingPanel(QWidget):
    """A frameless, translucent, always-on-top window holding one rounded panel.

    Hidden from screen capture, so the planner never sees it."""

    def __init__(self, width: int, *, takes_focus: bool):
        super().__init__(None)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
        if not takes_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        if not takes_focus:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(width + 2 * theme.SHADOW_MARGIN)
        self.setStyleSheet(theme.PANEL_STYLE)
        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        shadow = QGraphicsDropShadowEffect(self.panel)
        shadow.setBlurRadius(theme.SHADOW_MARGIN * 1.6)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 150))
        self.panel.setGraphicsEffect(shadow)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*(theme.SHADOW_MARGIN,) * 4)
        outer.addWidget(self.panel)
        self._capture_hidden = False

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._capture_hidden and win32.IS_WINDOWS:
            self._capture_hidden = win32.hide_from_capture(int(self.winId()))

    def place(self, screen_rect) -> None:
        """Centre horizontally at the top of `screen_rect`. The window is larger
        than the panel by its shadow, which may hang off the screen's edge."""
        self.adjustSize()
        x = screen_rect.x() + (screen_rect.width() - self.width()) // 2
        self.move(x, screen_rect.y() + theme.FROM_TOP - theme.SHADOW_MARGIN)


def app_icon() -> QIcon:
    """A falling spark: a bright dot with a short trail above it."""
    pixmap = QPixmap(QSize(ICON_SIZE, ICON_SIZE))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.INK))
    painter.drawRoundedRect(2, 2, ICON_SIZE - 4, ICON_SIZE - 4, 15, 15)
    trail = QPen(QColor(theme.SKY))
    trail.setCapStyle(Qt.PenCapStyle.RoundCap)
    for width, alpha, top in ((5.0, 70, 13), (5.0, 140, 23)):
        shade = QColor(theme.SKY)
        shade.setAlpha(alpha)
        trail.setColor(shade)
        trail.setWidthF(width)
        painter.setPen(trail)
        painter.drawLine(QPointF(ICON_SIZE / 2, top), QPointF(ICON_SIZE / 2, top + 5))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.SKY))
    painter.drawEllipse(QPointF(ICON_SIZE / 2, 43), 8.5, 8.5)
    painter.end()
    return QIcon(pixmap)
