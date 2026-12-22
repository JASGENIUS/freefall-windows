"""Which screen Freefall's bar and card belong on."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QCursor, QGuiApplication, QScreen

from .. import win32


def work_area(chosen: int) -> QRect:
    """The part of a screen windows may use. `chosen`: a display from the settings, or 0 and below for no fixed one."""
    screens = QGuiApplication.screens()
    screen = screens[chosen - 1] if 0 < chosen <= len(screens) else active_screen()
    return (screen or QGuiApplication.primaryScreen()).availableGeometry()


def active_screen() -> QScreen | None:
    """The screen the user is working on: the one with the window they are typing in. The mouse may be
    resting on another monitor, and a bar that opens over there looks like a shortcut that does nothing."""
    centre = win32.window_centre(win32.foreground_window()) if win32.IS_WINDOWS else None
    screen = QGuiApplication.screenAt(QPoint(*centre)) if centre else None
    return screen or QGuiApplication.screenAt(QCursor.pos())
