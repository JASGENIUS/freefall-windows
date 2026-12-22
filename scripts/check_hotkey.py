"""Check the global shortcut plumbing: registration, and that Qt hands WM_HOTKEY to our filter."""

import ctypes

from PySide6.QtWidgets import QApplication

from freefall_win import win32
from freefall_win.controller import HOTKEY_ID, HotkeyFilter

app = QApplication([])
presses = []
hotkey_filter = HotkeyFilter(lambda: presses.append(1))
app.installNativeEventFilter(hotkey_filter)
modifiers, key = win32.parse_hotkey("ctrl+space")
print("registered ctrl+space:", win32.register_hotkey(HOTKEY_ID, modifiers, key))
thread = ctypes.windll.kernel32.GetCurrentThreadId()
ctypes.windll.user32.PostThreadMessageW(thread, win32.WM_HOTKEY, HOTKEY_ID, 0)
app.processEvents()
print("filter saw the shortcut:", len(presses) == 1)
win32.unregister_hotkey(HOTKEY_ID)
