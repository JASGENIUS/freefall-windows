"""The settings window: a list on the left, and the page for what is picked there on the right.

It changes nothing itself: it says what the user picked, and the controller shows the settings again once they
are changed."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QFont, QIcon, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QStackedWidget,
    QStyledItemDelegate,
    QWidget,
)

from .. import settings
from ..system import desk
from ..words import IS_MAC
from . import theme
from .general_page import GeneralPage
from .phone_page import PhonePage
from .planner_page import PlannerPage
from .pointer_page import PointerPage
from .widgets import app_icon

SIZE = (840, 700)
RAIL_WIDTH = 196
ROW_HEIGHT = 36
TICK = 14
GENERAL, PERMISSIONS, POINTER, PHONE = "general", "permissions", "pointer", "phone"
PERMISSION_ROW = ((PERMISSIONS, "Permissions"),) if IS_MAC else ()  # Windows does not ask
PAGE = Qt.ItemDataRole.UserRole
IN_USE = PAGE + 1


class Rail(QStyledItemDelegate):
    """The rows of the list on the left. The planner in use has a tick."""

    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, option, index)
        if index.data(IN_USE):
            box = QRectF(option.rect)
            spot = box.topRight() + QPointF(-TICK - 14, (box.height() - TICK) / 2)
            QIcon(str(theme.ART / f"check-{theme.shade().name}.svg")).paint(
                painter, QRectF(spot, QSizeF(TICK, TICK)).toRect()
            )


class SettingsWindow(QWidget):
    def __init__(self, display_count: int) -> None:
        super().__init__()
        self.setObjectName("sheet")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setWindowTitle("Freefall settings")
        self.setWindowIcon(app_icon())
        self.resize(*SIZE)
        self._current = settings.Settings()
        self.general = GeneralPage(display_count)
        self.planner = PlannerPage()
        self.pointer = PointerPage()
        self.phone = PhonePage()
        self.pages = QListWidget()
        self.pages.setAccessibleName("Pages")
        self.pages.setObjectName("rail")
        self.pages.setFixedWidth(RAIL_WIDTH)
        self.pages.setFont(theme.text_font(14))
        self.pages.setItemDelegate(Rail(self.pages))
        own = ((GENERAL, "General"), *PERMISSION_ROW, (POINTER, "Pointer"), (PHONE, "Phone"), ("", "Who plans"))
        for page, name in (*own, *settings.PLANNER_NAMES.items()):
            item = QListWidgetItem(name)
            item.setData(PAGE, page)
            item.setSizeHint(QSize(0, ROW_HEIGHT))
            if not page:
                item.setFlags(Qt.ItemFlag.NoItemFlags)  # a title over the planners
                item.setFont(theme.text_font(12, QFont.Weight.DemiBold))
            self.pages.addItem(item)
        self.pages.currentItemChanged.connect(lambda *_: self._show_page())
        self.stack = QStackedWidget()
        self._own = {GENERAL: self.general, POINTER: self.pointer, PHONE: self.phone}
        if IS_MAC:
            from .permissions_page import PermissionsPage

            self._own[PERMISSIONS] = PermissionsPage()
        for page in self._own.values():
            self.stack.addWidget(self._scrolling(page))
        self.stack.addWidget(self.planner)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.pages)
        layout.addWidget(self.stack, 1)

    @staticmethod
    def _scrolling(page: QWidget) -> QScrollArea:
        """For a small screen, or large text."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(page)
        return scroll

    @property
    def page(self) -> str:
        item = self.pages.currentItem()
        return item.data(PAGE) if item is not None else GENERAL

    def open(self, page: str, screen_rect: QRect) -> None:
        """Show the window on this page, in the middle of the screen when it was closed."""
        self.pages.blockSignals(True)
        for index in range(self.pages.count()):
            if self.pages.item(index).data(PAGE) == page:
                self.pages.setCurrentRow(index)
        self.pages.blockSignals(False)
        if not self.isVisible():
            self.resize(min(self.width(), screen_rect.width()), min(self.height(), screen_rect.height() - 40))
            self.move(screen_rect.center() - self.rect().center())
        self._show_page()
        self.showNormal()
        self.raise_()
        desk.take_foreground(int(self.winId()))
        self.activateWindow()

    def show_settings(self, current: settings.Settings) -> None:
        """The settings as they are now. Keeps the page, and asks nobody anything while the window is closed."""
        self._current = current
        self.general.show_settings(current)
        self.pointer.show_settings(current)
        self.phone.show_settings(current)
        for index in range(self.pages.count()):  # the planner in use stands out
            item = self.pages.item(index)
            if item.data(PAGE):
                in_use = item.data(PAGE) == current.planner
                item.setFont(theme.text_font(14, QFont.Weight.DemiBold if in_use else QFont.Weight.Normal))
                item.setData(IN_USE, in_use)
        if self.isVisible():
            self._show_page()

    def _show_page(self) -> None:
        own = tuple(self._own)
        self.stack.setCurrentIndex(own.index(self.page) if self.page in own else len(own))
        if self.page not in own:
            self.planner.show_planner(self.page, self._current)
