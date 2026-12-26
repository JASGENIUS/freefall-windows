"""The few Win32 calls the interface needs. ctypes only. mac.py has the same ones for a Mac."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from ctypes import wintypes

from . import microphone

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WDA_EXCLUDEFROMCAPTURE = 0x0000_0011
KEY_DOWN_BIT = 0x8000
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x0000_0020
SPI_GETCLIENTAREAANIMATION = 0x1042

# Left, right and middle mouse button; Shift, Ctrl, Alt and both Windows keys.
HELD_INPUT = (0x01, 0x02, 0x04, 0x10, 0x11, 0x12, 0x5B, 0x5C)

MODIFIERS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN}
NAMED_KEYS = {"space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73}

IS_WINDOWS = sys.platform == "win32"
IN_PIXELS = True  # a position on the desktop is in pixels, whatever the display's scaling
_user32 = ctypes.WinDLL("user32", use_last_error=True) if IS_WINDOWS else None
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True) if IS_WINDOWS else None
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
DESKTOP_CLASSES = frozenset({"Progman", "WorkerW"})


class GuiThreadInfo(ctypes.Structure):
    """GUITHREADINFO: which window of a thread has the keyboard, among others."""

    _fields_ = (
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    )


if IS_WINDOWS:
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
    _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.WindowFromPoint.argtypes = [wintypes.POINT]
    _user32.WindowFromPoint.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GuiThreadInfo)]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]


def start_up() -> None:
    """Nothing to do on Windows."""


SPEECH_RESTS_AFTER_S = 0  # never: loading it again onto the graphics card takes longer than a sentence


def give_back_memory() -> None:
    """Windows takes back what is free by itself."""


def open_microphone(on_sound: Callable[[bytes], None], rate_hz: int, piece: int = 0) -> microphone.Microphone:
    """`piece`: how many samples to hand over at a time; 0 leaves it to the system. It hears until it is closed."""
    return microphone.Microphone(on_sound, rate_hz, piece)


def warm_up_microphone() -> None:
    """Do the slow part of opening one ahead of time."""
    microphone.warm_up()


def speech_threads() -> int:
    """Measured on a 20-thread laptop: 8 is about a fifth faster than upstream's 4, and more is slower."""
    return 8


def not_allowed(_acting: bool) -> str:
    """Windows lets every program see the screen and use the mouse."""
    return ""


def parse_hotkey(text: str) -> tuple[int, int]:
    """("ctrl+space") -> (modifier flags, virtual key). Raises ValueError on an unknown key."""
    parts = [p.strip().lower() for p in text.split("+") if p.strip()]
    if len(parts) < 2:
        raise ValueError("a shortcut needs a modifier and a key, such as ctrl+space")
    *modifier_names, key_name = parts
    modifiers = 0
    for name in modifier_names:
        if name not in MODIFIERS:
            raise ValueError(f"unknown modifier: {name}")
        modifiers |= MODIFIERS[name]
    if key_name in NAMED_KEYS:
        return modifiers, NAMED_KEYS[key_name]
    if len(key_name) == 1 and key_name.isascii() and key_name.isalnum():
        return modifiers, ord(key_name.upper())
    raise ValueError(f"unknown key: {key_name}")


def is_in_the_way(modifiers: int, key: int) -> bool:
    """Whether this shortcut would take keys that people use all the time: Shift+A, Ctrl+C, Alt+F4. A shortcut works
    in every program, so the others would not get them any more. Space needs Ctrl, Alt or Win. Anything else needs two."""
    held = [flag for flag in (MOD_CONTROL, MOD_ALT, MOD_SHIFT, MOD_WIN) if modifiers & flag]
    return held in ([], [MOD_SHIFT]) or (key != NAMED_KEYS["space"] and len(held) < 2)


def on_hotkey(_call: Callable[[], None]) -> None:
    """Windows posts a message instead (ui/hotkey.py)."""


def register_hotkey(hotkey_id: int, modifiers: int, key: int) -> bool:
    """Register a global shortcut for this thread. False when another program holds it."""
    return bool(_user32.RegisterHotKey(None, hotkey_id, modifiers | MOD_NOREPEAT, key))


def unregister_hotkey(hotkey_id: int) -> None:
    _user32.UnregisterHotKey(None, hotkey_id)


def key_is_down(key: int) -> bool:
    return bool(_user32.GetAsyncKeyState(key) & KEY_DOWN_BIT)


def holds_input() -> bool:
    """Whether a mouse button or a modifier key is down right now, as in the middle of a drag."""
    return IS_WINDOWS and any(key_is_down(key) for key in HELD_INPUT)


def foreground_window() -> int:
    return int(_user32.GetForegroundWindow() or 0)


def window_at(x: int, y: int) -> int:
    return int(_user32.WindowFromPoint(wintypes.POINT(x, y)) or 0)


def window_class(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(64)
    return name.value if hwnd and _user32.GetClassNameW(hwnd, name, len(name)) else ""


def focused_window() -> int:
    """The control that gets what is typed, inside the window in front."""
    info = GuiThreadInfo(cbSize=ctypes.sizeof(GuiThreadInfo))
    thread = _user32.GetWindowThreadProcessId(foreground_window(), None)
    return int(info.hwndFocus or 0) if thread and _user32.GetGUIThreadInfo(thread, ctypes.byref(info)) else 0


def typing_picks_an_icon() -> bool:
    """Whether the desktop itself has the keyboard. Windows then takes typed letters as the name of an icon
    to select, and Enter opens it. Renaming an icon is typing into a text field like any other."""
    if not IS_WINDOWS or window_class(foreground_window()) not in DESKTOP_CLASSES:
        return False
    return window_class(focused_window()) != "Edit"


def is_ours(hwnd: int) -> bool:
    """Whether a window is one of Freefall's that takes clicks. Its pointer and status card let them through."""
    if not hwnd or _user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT:
        return False
    process = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process))
    return process.value == os.getpid()


def meant_for_us(kind: str) -> bool:
    """Whether the user's click or key press goes to a window of Freefall's, such as its Allow button."""
    if not IS_WINDOWS:
        return False
    if kind != "mouse_down":
        return is_ours(foreground_window())
    at = cursor_pos()
    return at is not None and is_ours(window_at(*at))


def window_centre(hwnd: int) -> tuple[int, int] | None:
    """The middle of a window, in desktop pixels; None when there is no such window."""
    rect = wintypes.RECT()
    if not hwnd or not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2


def cursor_pos() -> tuple[int, int] | None:
    """Where the mouse pointer is, in desktop pixels; None when Windows will not say (a locked screen)."""
    point = wintypes.POINT()
    if not IS_WINDOWS or not _user32.GetCursorPos(ctypes.byref(point)):
        return None
    return int(point.x), int(point.y)


def set_cursor_pos(x: int, y: int) -> None:
    if IS_WINDOWS:
        _user32.SetCursorPos(int(x), int(y))


def restore_foreground(hwnd: int) -> None:
    """Give keyboard focus back to the window the user was in."""
    if hwnd and _user32.IsWindow(hwnd):
        _user32.SetForegroundWindow(hwnd)


def take_foreground(hwnd: int) -> bool:
    """Make one of our windows the one that gets the keyboard.

    Windows refuses this to a program that is not already in front, and then
    the prompt bar would be on screen while typing still went to another app.
    Joining our input queue to the front window's for a moment is the accepted
    way around it. Returns whether the window is in front afterwards."""
    front = _user32.GetForegroundWindow()
    if front == hwnd:
        return True
    ours = _kernel32.GetCurrentThreadId()
    theirs = _user32.GetWindowThreadProcessId(front, None) if front else 0
    joined = bool(theirs and theirs != ours and _user32.AttachThreadInput(ours, theirs, True))
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            _user32.AttachThreadInput(ours, theirs, False)
    return _user32.GetForegroundWindow() == hwnd


def move_window(hwnd: int, x: int, y: int) -> None:
    """Put a window's top-left corner at a desktop pixel, without resizing or activating it."""
    _user32.SetWindowPos(hwnd, HWND_TOPMOST, int(x), int(y), 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)


def set_click_through(hwnd: int, on: bool) -> None:
    """Let mouse input pass through one of our windows (or stop doing so).

    While the planner is acting, a click it aims at something under our window
    must reach that thing, never our own buttons."""
    style = _user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    wanted = style | WS_EX_TRANSPARENT if on else style & ~WS_EX_TRANSPARENT
    if wanted != style:
        _user32.SetWindowLongW(hwnd, GWL_EXSTYLE, wanted)


def notches() -> list[tuple[float, float, float, float]]:
    """Only on a MacBook: where a display has a cut-out for its camera."""
    return []


def animations_on() -> bool:
    """Whether the user wants things to move: "Animation effects" in Windows' accessibility settings."""
    if not IS_WINDOWS:
        return True
    on = wintypes.BOOL(True)
    _user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(on), 0)
    return bool(on.value)


def hide_from_capture(hwnd: int) -> bool:
    """Keep one of our windows out of screenshots, so the planner never sees or clicks it."""
    return bool(_user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
