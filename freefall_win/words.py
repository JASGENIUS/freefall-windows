"""What things are called on the system Freefall runs on. Imports nothing, so that the brain can use it too."""

from __future__ import annotations

import sys

IS_MAC = sys.platform == "darwin"

PRODUCT = "Freefall for Mac" if IS_MAC else "Freefall for Windows"
COMPUTER = "Mac" if IS_MAC else "PC"
SYSTEM = "macOS" if IS_MAC else "Windows"
MENU = "menu bar menu" if IS_MAC else "tray menu"  # where everything is that has no window
ICON = "menu bar icon" if IS_MAC else "tray icon"
CORNER = "at the top of the screen" if IS_MAC else "near the clock"
KEY_STORE = "your Mac's keychain" if IS_MAC else "Windows Credential Manager"
VARIABLE = "variable" if IS_MAC else "Windows variable"
SHORTCUT_KEYS = "Ctrl, Option, Shift and Cmd" if IS_MAC else "Ctrl, Alt, Shift and Win"
NOTES_APP = "Notes" if IS_MAC else "Notepad"
