"""The settings window: a list on the left, and the page for what is picked there on the right.

An ordinary window with Windows' own controls. It changes nothing itself: it says what the user picked, and the
controller shows the settings again once they are changed."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QScrollArea, QStackedWidget, QWidget

from .. import settings, win32
from . import theme
from .general_page import GeneralPage
from .planner_page import PlannerPage
from .widgets import app_icon

SIZE = (800, 620)
LIST_WIDTH = 190
GENERAL = "general"
PAGE = Qt.ItemDataRole.UserRole


class SettingsWindow(QWidget):
    def __init__(self, display_count: int) -> None:
        super().__init__()
        self.setWindowTitle("Freefall settings")
        self.setWindowIcon(app_icon())
        self.resize(*SIZE)
        self._current = settings.Settings()
        self.general = GeneralPage(display_count)
        self.planner = PlannerPage()
        self.pages = QListWidget()
        self.pages.setAccessibleName("Pages")
        self.pages.setFixedWidth(LIST_WIDTH)
        for page, name in ((GENERAL, "General"), ("", "Planner"), *settings.PLANNER_NAMES.items()):
            item = QListWidgetItem(name)
            item.setData(PAGE, page)
            if not page:
                item.setFlags(Qt.ItemFlag.NoItemFlags)  # a title over the planners
                item.setFont(theme.ui_font(9, QFont.Weight.DemiBold))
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
        layout.setContentsMargins(8, 8, 0, 0)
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
                font = item.font()
                font.setBold(item.data(PAGE) == current.planner)
                item.setFont(font)
        if self.isVisible():
            self._show_page()

    def _show_page(self) -> None:
        self.stack.setCurrentIndex(0 if self.page == GENERAL else 1)
        if self.page != GENERAL:
            self.planner.show_planner(self.page, self._current)
