"""The global shortcut: Windows posts a message, and this hands it on. macOS calls back by itself."""

from __future__ import annotations

from collections.abc import Callable
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter

from .. import win32
from ..system import desk

HOTKEY_ID = 0xFF01


class HotkeyFilter(QAbstractNativeEventFilter):
    """Calls `on_press` when the global shortcut goes down."""

    def __init__(self, on_press: Callable[[], None]) -> None:
        super().__init__()
        self._on_press = on_press
        desk.on_hotkey(on_press)

    def nativeEventFilter(self, _event_type, message):
        if not win32.IS_WINDOWS:
            return False, 0
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == win32.WM_HOTKEY and msg.wParam == HOTKEY_ID:
            self._on_press()
            return True, 0
        return False, 0
