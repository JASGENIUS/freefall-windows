"""The settings window: a list on the left, and the page for what is picked there on the right.

A blue rail with the pages, and the open one is a white tab that runs on into its page. It changes nothing itself: it says what the user picked, and the
controller shows the settings again once they are changed."""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QScrollArea, QStackedWidget, QWidget

from .. import settings, win32
from . import theme
from .general_page import GeneralPage
from .planner_page import PlannerPage
from .widgets import app_icon

SIZE = (820, 660)
RAIL_WIDTH = 200
ROW_HEIGHT = 34
DOT = 8
GENERAL = "general"
PAGE = Qt.ItemDataRole.UserRole


def _dot(in_use: bool) -> QIcon:
    """A dot before the planner in use, and as much room before the others."""
    icon = QIcon()
    for mode, colour in ((QIcon.Mode.Normal, theme.WHITE), (QIcon.Mode.Selected, theme.BLUE)):
        pixmap = QPixmap(4 * DOT, 4 * DOT)  # drawn large, for sharp screens
        pixmap.fill(Qt.GlobalColor.transparent)
        if in_use:
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colour))
            painter.drawEllipse(pixmap.rect())
            painter.end()
        icon.addPixmap(pixmap, mode)
    return icon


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
        self.pages = QListWidget()
        self.pages.setAccessibleName("Pages")
        self.pages.setObjectName("rail")
        self.pages.setFixedWidth(RAIL_WIDTH)
        self.pages.setFont(theme.text_font(14))
        self.pages.setIconSize(QSize(DOT, DOT))
        for page, name in ((GENERAL, "General"), ("", "Planner"), *settings.PLANNER_NAMES.items()):
            item = QListWidgetItem(name)
            item.setData(PAGE, page)
            item.setSizeHint(QSize(0, ROW_HEIGHT))
            item.setIcon(_dot(in_use=False))
            if not page:
                item.setFlags(Qt.ItemFlag.NoItemFlags)  # a title over the planners
                item.setFont(theme.text_font(12, QFont.Weight.DemiBold))
            self.pages.addItem(item)
        self.pages.currentItemChanged.connect(lambda *_: self._show_page())
        scroll = QScrollArea()  # for a small screen, or large text
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(self.general)
        self.stack = QStackedWidget()
        self.stack.addWidget(scroll)
        self.stack.addWidget(self.planner)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.pages)
        layout.addWidget(self.stack, 1)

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
        if win32.IS_WINDOWS:
            win32.take_foreground(int(self.winId()))
        self.activateWindow()

    def show_settings(self, current: settings.Settings) -> None:
        """The settings as they are now. Keeps the page, and asks nobody anything while the window is closed."""
        self._current = current
        self.general.show_settings(current)
        for index in range(self.pages.count()):  # the planner in use stands out
            item = self.pages.item(index)
            if item.data(PAGE):
                in_use = item.data(PAGE) == current.planner
                item.setFont(theme.text_font(14, QFont.Weight.Bold if in_use else QFont.Weight.Normal))
                item.setIcon(_dot(in_use))
        if self.isVisible():
            self._show_page()

    def _show_page(self) -> None:
        self.stack.setCurrentIndex(0 if self.page == GENERAL else 1)
        if self.page != GENERAL:
            self.planner.show_planner(self.page, self._current)
