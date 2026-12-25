"""Small shared pieces: the panel that hangs from the top of the screen, the step marks, the app icon."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from ..system import desk
from . import theme
from .notch import GROW_MS, Ears, Shape, Size, notch_on, outline
from .parachute import Silk, draw_parachute

DROP_MS = 130
BLINK_MS = 500
MARK_HEIGHT = 4
MARK_WIDTH, MARK_GAP = 14.0, 3.0
EAR_MARK_WIDTH, EAR_MARK_GAP, EAR_MARKS_WIDE = 6.0, 2.0, 30
EAR_CHUTE = 20
ANY_WIDTH = 16777215  # Qt's word for no limit
FADE_FROM, FADE_TO = 0.38, 0.85  # when, while the shape grows out of the notch, the words come up on it
SHADOW_STRENGTH = 15  # the alpha of one layer of the shadow, next to the panel
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 256)


class StepMarks(QWidget):
    """One mark for each step that ran. The next one blinks, so that a long think does not look like a hang."""

    def __init__(self, width: float = MARK_WIDTH, gap: float = MARK_GAP, *, to_the_right: bool = False):
        super().__init__()
        self.setFixedHeight(MARK_HEIGHT)
        self.steps = 0
        self._width, self._gap, self._to_the_right = width, gap, to_the_right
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
        pitch = min(self._width + self._gap, self.width() / count)
        gap = self._gap if pitch > 3 * self._gap else pitch / 3
        begin = self.width() - count * pitch + gap if self._to_the_right else 0.0
        return [QRectF(begin + n * pitch, 0, pitch - gap, MARK_HEIGHT) for n in range(count)]

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        *done, following = self.marks()
        for mark in done:
            painter.fillRect(mark, self._ink)
        faint = QColor(self._ink)
        faint.setAlphaF(0.55 if self._lit else 0.15)
        painter.fillRect(following, faint)


class Chute(QWidget):
    """The small parachute on a panel. Its colour says what is going on."""

    def __init__(self, size: int) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self._colour = theme.BLACK

    def set_colour(self, colour: str) -> None:
        self._colour = colour
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        silk = Silk(self._colour, f"#80{self._colour[1:]}", self._colour)
        draw_parachute(painter, QPointF(self.width() / 2, self.height() - 1), self.height() - 2, silk, halo=False)


def hanging(rect: QRectF, radius: float) -> QPainterPath:
    """`rect` with round corners at the bottom only: its top is the edge of the screen."""
    path = QPainterPath()
    path.addRoundedRect(rect.adjusted(0, -2 * radius, 0, 0), radius, radius)
    return path


class FloatingPanel(QWidget):
    """A translucent, always-on-top window with one panel that hangs from the top edge of the screen.

    The window paints the panel and its shadow itself: an effect on the panel would be worked out again for
    every mark that blinks. Hidden from screen capture, so the planner never sees it.

    On the screen of a MacBook it hangs from the notch instead: the shape behind it grows out of the notch, and there is
    room beside the notch too (`ears`)."""

    def __init__(self, width: int | None, *, takes_focus: bool, radius: int = theme.PANEL_RADIUS, chute: int = 22):
        super().__init__(None)
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
        flags |= Qt.WindowType.NoDropShadowWindowHint
        if not takes_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)  # also while another program is in front
        if not takes_focus:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        if width is not None:  # None: as wide as what is in it
            self.setFixedWidth(width + 2 * theme.SHADOW)
        self._radius = radius
        self.panel = QFrame(self)
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(theme.SHADOW, 0, theme.SHADOW, theme.SHADOW)
        self._outer.setSpacing(0)
        self._outer.addWidget(self.panel)
        self.notch: QRectF | None = None
        self.ears: Ears | None = None  # made for the first notch
        self._size: Size | None = None  # of the shape behind it, while it is in a notch
        self.chute = Chute(chute)
        self.greys: theme.Shade | None = None
        self.signal, self._loud = theme.TO_READ, False
        self._dress()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._dress)
        self._capture_hidden = False
        self._drop = QVariantAnimation(self)
        self._drop.setDuration(DROP_MS)
        self._drop.setStartValue(0.0)
        self._drop.setEndValue(1.0)
        self._drop.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._drop.valueChanged.connect(self._hang)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(GROW_MS)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.valueChanged.connect(self._come_up)

    def set_signal(self, signal: str, *, loud: bool = False) -> None:
        """What is going on, for the parachute to show. `loud` turns the greys of the panel around."""
        self.signal, self._loud = signal, loud
        self._dress()

    def _dress(self, *_scheme) -> None:
        greys, chip_height = theme.shade(), theme.CHIP_HEIGHT
        if self.notch is not None:
            greys, chip_height = theme.NOTCH, theme.EAR_CHIP_HEIGHT
        elif self._loud:
            greys = theme.DAY if greys is theme.NIGHT else theme.NIGHT
        for chute in (self.chute, self.ears.chute) if self.ears else (self.chute,):
            chute.set_colour(theme.SIGNALS[self.signal] or greys.ink)
        if greys is not self.greys:
            self.greys = greys
            for part in (self, *self.findChildren(QWidget)):  # Qt passes a new style on only to what has one
                part.ensurePolished()
            self.setStyleSheet(theme.panel_style(greys, chip_height))
            self.update()

    def _hang(self, part: float) -> None:
        """Let the panel down: `part` of it is below the edge."""
        rect = self.contentsRect().adjusted(theme.SHADOW, 0, -theme.SHADOW, -theme.SHADOW)
        self.panel.move(rect.x(), round((part - 1.0) * rect.height()))
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._capture_hidden:
            self._capture_hidden = desk.hide_from_capture(int(self.winId()))
        if self.notch is not None:
            self._size = None
            self._hold_shape()
        elif desk.animations_on():
            self._hang(0.0)
            self._drop.start()

    def hideEvent(self, event) -> None:
        self._drop.stop()
        if self._size is not None:
            self._leave_shape()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        if self.notch is not None:
            self._paint_in_notch(event.rect())
            return
        panel = QRectF(self.panel.geometry())
        painter = QPainter(self)
        inside = self.panel.geometry().adjusted(self._radius, 0, -self._radius, -self._radius)
        if inside.contains(event.rect()):  # a mark that blinks: there is no edge to draw
            painter.fillRect(event.rect(), QColor(self.greys.card))
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for reach in range(theme.SHADOW - 2, 0, -1):
            strength = SHADOW_STRENGTH * (1 - reach / (theme.SHADOW - 1)) ** 2
            painter.setBrush(QColor(0, 0, 0, max(1, round(strength))))
            painter.drawPath(hanging(panel.adjusted(-reach, 0, reach, reach), self._radius + reach))
        painter.setBrush(QColor(self.greys.line))  # seen on a window that has the panel's own colour
        painter.drawPath(hanging(panel, self._radius))
        painter.setBrush(QColor(self.greys.card))
        painter.drawPath(hanging(panel.adjusted(1, 0, -1, -1), self._radius - 1))

    def place(self, screen_rect: QRect) -> None:
        """Hang it from the middle of the top of `screen_rect`, or from the notch of that screen."""
        notch, before = notch_on(screen_rect), self.notch
        self.notch = notch
        if (notch is None) != (before is None):
            self._change_to(notch is not None)
        self.arrange()
        self.adjustSize()
        if notch is None:
            x = screen_rect.x() + (screen_rect.width() - self.width()) // 2
            self.move(x, screen_rect.y() + theme.FROM_TOP)
            return
        self.move(round(notch.center().x() - self.width() / 2), round(notch.y()))
        if self.isVisible():
            self._hold_shape()

    # ------------------------------------------------------------- in the notch
    def arrange(self) -> None:
        """What goes where, before the size is worked out: beside and below the notch, or all on the panel."""
        if self.notch is not None:
            self.ears.sit(self.notch, low=self.panel.isHidden())

    def set_width(self, width: float) -> None:
        self.setFixedWidth(2 * round(width / 2) + 2 * theme.SHADOW)  # even: the middle of a notch is a whole point

    def _change_to(self, in_notch: bool) -> None:
        if in_notch and self.ears is None:
            marks = StepMarks(EAR_MARK_WIDTH, EAR_MARK_GAP, to_the_right=True)
            marks.setFixedWidth(EAR_MARKS_WIDE)
            marks.set_ink(theme.NOTCH.ink)
            self.ears = Ears(Chute(EAR_CHUTE), marks)
            self._outer.insertWidget(0, self.ears)
        self.ears.setVisible(in_notch)
        self.chute.setVisible(not in_notch)
        self.panel.show()
        if self._size is not None:
            self._leave_shape()
        self._drop.stop()
        self._dress()

    def _hold_shape(self) -> None:
        """Have the black shape as big as this, and bring up what is on it once there is room."""
        height = self.height() - theme.SHADOW
        size = Size.of(self.width() - 2 * theme.SHADOW, height, self.notch)
        Shape.shared().hold(self, self.notch, size)
        if size == self._size:
            return
        self._size = size
        self._fade.stop()
        if desk.animations_on():
            self._come_up(0.0)
            self._fade.start()

    def _leave_shape(self) -> None:
        self._size = None
        self._fade.stop()
        self.setWindowOpacity(1.0)
        Shape.shared().let_go(self)

    def _come_up(self, part: float) -> None:
        self.setWindowOpacity(min(1.0, max(0.0, (part - FADE_FROM) / (FADE_TO - FADE_FROM))))

    def _paint_in_notch(self, area: QRect) -> None:
        """Black on the black shape: this window is what gets the clicks."""
        painter, black = QPainter(self), QColor(theme.NOTCH.card)
        whole = QRectF(self.rect()).adjusted(theme.SHADOW, 0, -theme.SHADOW, -theme.SHADOW)
        size = Size.of(whole.width(), whole.height(), self.notch)
        inside = whole.adjusted(0, size.flare, 0, -size.radius).toAlignedRect()
        if inside.contains(area):  # a mark that blinks: there is no edge to draw
            painter.fillRect(area, black)
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(black)
        painter.drawPath(outline(whole.center().x(), size))


ICON_SILK = Silk("#FFFFFF", "#8E8E8E", "#FFFFFF")
MASK_SILK = Silk("#FF000000", "#73000000", "#FF000000")  # with how much of each is there
MENU_BAR_ICON = 18  # points


def canopy_picture(size: int) -> QPixmap:
    """The app icon: a white parachute on a dark tile, which goes with a light and a dark taskbar."""
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.BLACK))
    painter.drawRoundedRect(QRectF(0, 0, size, size), 0.22 * size, 0.22 * size)
    draw_parachute(painter, QPointF(size / 2, 0.87 * size), 0.76 * size, ICON_SILK, halo=False)
    painter.end()
    return pixmap


def menu_bar_icon() -> QIcon:
    """The parachute alone, in one colour: macOS makes it black or white to go with the menu bar."""
    icon = QIcon()
    for scale in (1, 2):
        side = MENU_BAR_ICON * scale
        pixmap = QPixmap(QSize(side, side))
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_parachute(painter, QPointF(side / 2, 0.94 * side), 0.88 * side, MASK_SILK, halo=False)
        painter.end()
        pixmap.setDevicePixelRatio(scale)
        icon.addPixmap(pixmap)
    icon.setIsMask(True)
    return icon


def app_icon() -> QIcon:
    """The canopy, drawn for each size the system asks for instead of shrunk to it."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(canopy_picture(size))
    return icon
