"""Small shared pieces: the panel that hangs from the top of the screen, the step marks, the app icon."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from .. import win32
from . import theme

DROP_MS = 130
BLINK_MS = 500
MARK_HEIGHT = 4
MARK_WIDTH, MARK_GAP = 14.0, 3.0
SHADOW_STRENGTH = 17  # the alpha of one layer of the shadow, next to the panel
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


class StepMarks(QWidget):
    """One mark for each step that ran. The next one blinks, so that a long think does not look like a hang."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setFixedHeight(MARK_HEIGHT)
        self.steps = 0
        self._ink = QColor(theme.WHITE)
        self._lit = True
        self._blink = QTimer(self)
        self._blink.setInterval(BLINK_MS)
        self._blink.timeout.connect(self._toggle)

    def set_ink(self, ink: str) -> None:
        self._ink = QColor(ink)
        self.update()

    def set_steps(self, steps: int) -> None:
        self.steps = steps
        self.update()

    def _toggle(self) -> None:
        self._lit = not self._lit
        self.update()

    def showEvent(self, event) -> None:
        self._blink.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._blink.stop()
        super().hideEvent(event)

    def marks(self) -> list[QRectF]:
        """Where the marks go, the blinking one last. A long job makes them narrower, never fewer."""
        count = self.steps + 1
        pitch = min(MARK_WIDTH + MARK_GAP, self.width() / count)
        gap = MARK_GAP if pitch > 3 * MARK_GAP else pitch / 3
        return [QRectF(n * pitch, 0, pitch - gap, MARK_HEIGHT) for n in range(count)]

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        *done, following = self.marks()
        for mark in done:
            painter.fillRect(mark, self._ink)
        faint = QColor(self._ink)
        faint.setAlphaF(0.55 if self._lit else 0.15)
        painter.fillRect(following, faint)


def hanging(rect: QRectF, radius: float) -> QPainterPath:
    """`rect` with round corners at the bottom only: its top is the edge of the screen."""
    path = QPainterPath()
    path.addRoundedRect(rect.adjusted(0, -2 * radius, 0, 0), radius, radius)
    return path


class FloatingPanel(QWidget):
    """A translucent, always-on-top window with one panel that hangs from the top edge of the screen.

    The window paints the panel and its shadow itself: an effect on the panel would be worked out again for
    every mark that blinks. Hidden from screen capture, so the planner never sees it."""

    def __init__(self, width: int | None, *, takes_focus: bool, radius: int = theme.PANEL_RADIUS):
        super().__init__(None)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
        flags |= Qt.WindowType.NoDropShadowWindowHint
        if not takes_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        if not takes_focus:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        if width is not None:  # None: as wide as what is in it
            self.setFixedWidth(width + 2 * theme.SHADOW)
        self._radius = radius
        self.panel = QFrame(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(theme.SHADOW, 0, theme.SHADOW, theme.SHADOW)
        outer.addWidget(self.panel)
        self.cloth: theme.Cloth | None = None
        self.set_cloth(theme.TO_READ)
        self._capture_hidden = False
        self._drop = QVariantAnimation(self)
        self._drop.setDuration(DROP_MS)
        self._drop.setStartValue(0.0)
        self._drop.setEndValue(1.0)
        self._drop.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._drop.valueChanged.connect(self._hang)

    def set_cloth(self, cloth: theme.Cloth) -> None:
        if cloth != self.cloth:
            self.cloth = cloth
            for part in (self, *self.findChildren(QWidget)):  # Qt passes a new style on only to what has one
                part.ensurePolished()
            self.setStyleSheet(theme.panel_style(cloth))
            self.update()

    def _hang(self, part: float) -> None:
        """Let the panel down: `part` of it is below the edge."""
        rect = self.contentsRect().adjusted(theme.SHADOW, 0, -theme.SHADOW, -theme.SHADOW)
        self.panel.move(rect.x(), round((part - 1.0) * rect.height()))
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._capture_hidden and win32.IS_WINDOWS:
            self._capture_hidden = win32.hide_from_capture(int(self.winId()))
        if win32.animations_on():
            self._hang(0.0)
            self._drop.start()

    def hideEvent(self, event) -> None:
        self._drop.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        panel = QRectF(self.panel.geometry())
        painter = QPainter(self)
        inside = self.panel.geometry().adjusted(self._radius, 0, -self._radius, -self._radius)
        if inside.contains(event.rect()):  # a mark that blinks: there is no edge to draw
            painter.fillRect(event.rect(), QColor(self.cloth.fill))
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for reach in range(theme.SHADOW - 2, 0, -1):
            strength = SHADOW_STRENGTH * (1 - reach / (theme.SHADOW - 1)) ** 2
            painter.setBrush(QColor(0, 0, 0, max(1, round(strength))))
            painter.drawPath(hanging(panel.adjusted(-reach, 0, reach, reach), self._radius + reach))
        painter.setBrush(QColor(self.cloth.fill))
        painter.drawPath(hanging(panel, self._radius))

    def place(self, screen_rect: QRect) -> None:
        """Hang it from the middle of the top of `screen_rect`."""
        self.adjustSize()
        x = screen_rect.x() + (screen_rect.width() - self.width()) // 2
        self.move(x, screen_rect.y() + theme.FROM_TOP)


def draw_canopy(painter: QPainter, size: float) -> None:
    """An open parachute on a white tile, `size` pixels wide."""
    unit = size / 32
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.WHITE))
    painter.drawRoundedRect(QRectF(0, 0, size, size), 7 * unit, 7 * unit)
    left, right, rim, foot = 3.5 * unit, 28.5 * unit, 17 * unit, 28 * unit
    dome = QPainterPath(QPointF(left, rim))
    dome.arcTo(QRectF(left, 4 * unit, right - left, 2 * (rim - 4 * unit)), 180, -180)
    dome.closeSubpath()
    panels = 3 if size < 24 else 5  # five of them are a blur in the notification area
    painter.save()
    painter.setClipPath(dome)
    for n in range(panels):
        cloth = QColor(theme.SUN if n % 2 else theme.BLUE)
        painter.fillRect(QRectF(left + n * (right - left) / panels, 0, (right - left) / panels + 0.5, rim), cloth)
    painter.restore()
    pen = QPen(QColor(theme.BLACK), max(1.0, 1.5 * unit))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    for start in (left + unit, right - unit):
        painter.drawLine(QPointF(start, rim + unit), QPointF(size / 2, foot))


def canopy_picture(size: int) -> QPixmap:
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_canopy(painter, size)
    painter.end()
    return pixmap


def app_icon() -> QIcon:
    """The canopy, drawn for each size Windows asks for instead of shrunk to it."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(canopy_picture(size))
    return icon
