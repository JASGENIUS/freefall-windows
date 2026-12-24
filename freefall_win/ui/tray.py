"""The notification-area icon and its menu."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import __version__, protocol, settings
from ..words import IS_MAC
from .widgets import app_icon, menu_bar_icon

CHECK_FOR_UPDATES = "Check for updates"
MODE_NAMES = {protocol.MODE_DRY_RUN: "Watch (plan only)", protocol.MODE_DRIVE: "Act (mouse and keyboard)"}


def display_names(count: int) -> dict[int, str]:
    """What each choice of display is called, by its value in the settings."""
    names = {settings.DISPLAY_ALL: "All displays", 0: "The one the pointer is on"}
    return names | {n: f"Display {n}" for n in range(1, count + 1)}


class Tray(QSystemTrayIcon):
    ask_requested = Signal()
    stop_requested = Signal()
    restart_requested = Signal()
    quit_requested = Signal()
    planner_chosen = Signal(str)
    settings_requested = Signal()
    phone_requested = Signal()
    mode_chosen = Signal(str)
    display_chosen = Signal(int)
    confirmations_chosen = Signal(bool)
    listening_chosen = Signal(bool)
    update_requested = Signal()
    auto_update_chosen = Signal(bool)

    def __init__(self, display_count: int) -> None:
        super().__init__(menu_bar_icon() if IS_MAC else app_icon())
        self.menu = QMenu()
        self.ask_action = self.menu.addAction("Ask Freefall")
        self.ask_action.triggered.connect(self.ask_requested)
        self.stop_action = self.menu.addAction("Stop the task")
        self.stop_action.triggered.connect(self.stop_requested)
        self.menu.addSeparator()
        self._planners = self._choices("Planner", settings.PLANNER_NAMES, self.planner_chosen)
        self._modes = self._choices("Mode", MODE_NAMES, self.mode_chosen)
        self._displays = self._choices("Display", display_names(display_count), self.display_chosen)
        self.listening_action = self.menu.addAction("Always listening")
        self.listening_action.setCheckable(True)
        self.listening_action.triggered.connect(self.listening_chosen)
        self.confirmations_action = self.menu.addAction("Ask before risky steps")
        self.confirmations_action.setCheckable(True)
        self.confirmations_action.triggered.connect(self.confirmations_chosen)
        self.phone_action = self.menu.addAction("Talk from your phone...")
        self.phone_action.triggered.connect(self.phone_requested)
        self.settings_action = self.menu.addAction("Settings...")
        self.settings_action.triggered.connect(self.settings_requested)
        self.menu.addSeparator()
        self.version_action = self.menu.addAction(f"Version {__version__}")
        self.version_action.setEnabled(False)  # only there to be read
        self.update_action = self.menu.addAction(CHECK_FOR_UPDATES)
        self.update_action.triggered.connect(self.update_requested)
        self.auto_update_action = self.menu.addAction("Update automatically")
        self.auto_update_action.setCheckable(True)
        self.auto_update_action.triggered.connect(self.auto_update_chosen)
        self.menu.addSeparator()
        self.menu.addAction("Restart Freefall").triggered.connect(self.restart_requested)
        self.menu.addAction("Quit").triggered.connect(self.quit_requested)
        self.setContextMenu(self.menu)
        self.activated.connect(self._on_activated)

    def _choices(self, title: str, names: dict, chosen: Signal) -> dict:
        submenu = self.menu.addMenu(title)
        group = QActionGroup(submenu)
        actions = {}
        for value, name in names.items():
            action = QAction(name, submenu, checkable=True)
            action.triggered.connect(lambda _checked=False, v=value: chosen.emit(v))
            group.addAction(action)
            submenu.addAction(action)
            actions[value] = action
        return actions

    def show_settings(self, current: settings.Settings) -> None:
        self._planners[current.planner].setChecked(True)
        self._modes[current.effective_mode].setChecked(True)
        self._displays.get(current.display, self._displays[0]).setChecked(True)
        self.confirmations_action.setChecked(current.confirmations)
        self.listening_action.setChecked(current.listening)
        self.auto_update_action.setChecked(current.auto_update)
        mode = "Act" if current.effective_mode == protocol.MODE_DRIVE else "Watch"
        self.ask_action.setText(f"Ask Freefall\t{current.hotkey.title()}")
        listening = ", listening" if current.listening else ""
        self.setToolTip(f"Freefall: {settings.PLANNER_NAMES[current.planner]}, {mode}{listening}")

    def offer_update(self, version: str) -> None:
        """A version to pick in the menu, while Freefall doesn't update by itself. "" takes it away again."""
        self.update_action.setText(f"Update to {version}" if version else CHECK_FOR_UPDATES)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger and not IS_MAC:  # there a click opens the menu
            self.ask_requested.emit()
