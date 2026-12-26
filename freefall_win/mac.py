"""The few macOS calls the interface needs. win32.py has the same ones for Windows.

A window goes by the number Qt gives it (`winId`), a program by its process id. Positions are in points from the top
left corner of the main display, as Qt and mouse events have them. What is asked while a task runs is asked from the
thread that watches the mouse, so those calls are Core Graphics ones, which any thread may make.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable
from typing import Any

from . import mac_microphone, mac_permissions

IS_MAC = sys.platform == "darwin"
IN_PIXELS = False  # a position on the desktop is in points, whatever the display's scaling

if IS_MAC:
    import AppKit
    import objc
    import Quartz

    _carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")

# Carbon's modifier bits, for a shortcut that works in every program without any permission.
MOD_WIN, MOD_SHIFT, MOD_ALT, MOD_CONTROL = 0x0100, 0x0200, 0x0800, 0x1000
MODIFIERS = {
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "alt": MOD_ALT,
    "option": MOD_ALT,
    "shift": MOD_SHIFT,
    "cmd": MOD_WIN,
    "command": MOD_WIN,
    "win": MOD_WIN,
}
KEYS = {"space": 49, "enter": 36, "return": 36, "tab": 48, "f1": 122, "f2": 120, "f3": 99, "f4": 118}
KEYS |= dict(zip("asdfhgzxcv", range(10), strict=True))
KEYS |= {"b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22}
KEYS |= {"5": 23, "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40}
KEYS |= {"n": 45, "m": 46}

KEYBOARD_EVENTS = int.from_bytes(b"keyb", "big")
HOTKEY_PRESSED, HOTKEY_RELEASED = 5, 6
SIGNATURE = int.from_bytes(b"FFma", "big")

HID_STATE = 1  # what the keyboard and mouse themselves say, not what programs make up
MODIFIER_FLAGS = 0x0002_0000 | 0x0004_0000 | 0x0008_0000 | 0x0010_0000  # Shift, Ctrl, Option, Cmd
MOUSE_BUTTONS = (0, 1, 2)

EVERY_SPACE = 1 << 0 | 1 << 4 | 1 << 6 | 1 << 8  # on all desktops, still, not in Cmd+`, beside a full-screen window
ABOVE_THE_REST = 25  # NSStatusWindowLevel
NOT_SHARED = 0  # NSWindowSharingNone
IGNORING_OTHERS = 1 << 1
MENU_BAR_ONLY = 1  # NSApplicationActivationPolicyAccessory: no icon in the Dock
SPEECH_RESTS_AFTER_S = 300  # unused for this long, the speech model gives its memory back (over 1 GB)
STAY_AWAKE_IN_BACKGROUND = 0x00EF_FFFF  # NSActivityUserInitiatedAllowingIdleSystemSleep

_pass_through: set[int] = set()  # windows of ours that let clicks through, by macOS' own number
_kept: list[Any] = []  # what macOS only holds on to for as long as we do


# ----------------------------------------------------------------- start
def start_up() -> None:
    """Live in the menu bar, and keep answering at once: macOS puts a program without windows to sleep, and the wake
    word, the shortcut and the phone would then wait for it. The Mac itself still goes to sleep as always."""
    AppKit.NSApplication.sharedApplication().setActivationPolicy_(MENU_BAR_ONLY)
    info = AppKit.NSProcessInfo.processInfo()
    _kept.append(info.beginActivityWithOptions_reason_(STAY_AWAKE_IN_BACKGROUND, "Listening for the user"))


def give_back_memory() -> None:
    """Hand memory that is free again to macOS. By itself it stays with the program for later."""
    ctypes.CDLL(None).malloc_zone_pressure_relief(None, ctypes.c_size_t(0))


def open_microphone(on_sound: Callable[[bytes], None], rate_hz: int, piece: int = 0) -> mac_microphone.Microphone:
    """`piece`: how many samples to hand over at a time; 0 leaves it to the system. It hears until it is closed."""
    return mac_microphone.Microphone(on_sound, rate_hz, piece)


def warm_up_microphone() -> None:
    """Do the slow part of opening one ahead of time."""
    mac_microphone.warm_up()


def speech_threads() -> int:
    """The fast cores. On the slow ones a sentence takes longer, because the fast ones wait for them."""
    count, size = ctypes.c_int(0), ctypes.c_size_t(4)
    ctypes.CDLL(None).sysctlbyname(b"hw.perflevel0.physicalcpu", ctypes.byref(count), ctypes.byref(size), None, 0)
    return count.value or os.cpu_count() or 1


def not_allowed(acting: bool) -> str:
    """Why macOS would not let a request run, or nothing. `acting`: it will use the mouse and keyboard."""
    return mac_permissions.problem(acting)


# ----------------------------------------------------------------- the shortcut
class _HotKeyId(ctypes.Structure):
    _fields_ = (("signature", ctypes.c_uint32), ("id", ctypes.c_uint32))


class _EventType(ctypes.Structure):
    _fields_ = (("event_class", ctypes.c_uint32), ("kind", ctypes.c_uint32))


_Handler = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)


class _HotKey:
    """The one shortcut: macOS says when it goes down and when it comes up again."""

    def __init__(self) -> None:
        self.on_press: Callable[[], None] = lambda: None
        self.held = False
        self._reference = ctypes.c_void_p()
        self._handler: Any = None

    def _heard(self, _next: int, event: int, _data: int) -> int:
        self.held = _carbon.GetEventKind(ctypes.c_void_p(event)) == HOTKEY_PRESSED
        if self.held:
            self.on_press()
        return 0

    def _listen(self) -> bool:
        if self._handler is not None:
            return True
        kinds = (_EventType * 2)(*((KEYBOARD_EVENTS, kind) for kind in (HOTKEY_PRESSED, HOTKEY_RELEASED)))
        _carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        _carbon.GetEventKind.restype = ctypes.c_uint32
        target, handler = ctypes.c_void_p(_carbon.GetApplicationEventTarget()), _Handler(self._heard)
        if _carbon.InstallEventHandler(target, handler, ctypes.c_ulong(len(kinds)), kinds, None, None):
            return False
        self._handler = handler
        return True

    def take(self, number: int, modifiers: int, key: int) -> bool:
        if not self._listen():
            return False
        self.let_go()
        target = ctypes.c_void_p(_carbon.GetApplicationEventTarget())
        named, reference = _HotKeyId(SIGNATURE, number), ctypes.byref(self._reference)
        return not _carbon.RegisterEventHotKey(
            ctypes.c_uint32(key), ctypes.c_uint32(modifiers), named, target, ctypes.c_uint32(0), reference
        )

    def let_go(self) -> None:
        if self._reference:
            _carbon.UnregisterEventHotKey(self._reference)
        self._reference, self.held = ctypes.c_void_p(), False


_hotkey = _HotKey()


def parse_hotkey(text: str) -> tuple[int, int]:
    """("ctrl+space") -> (modifier bits, key code). Raises ValueError on an unknown key."""
    parts = [part.strip().lower() for part in text.split("+") if part.strip()]
    if len(parts) < 2:
        raise ValueError("a shortcut needs a modifier and a key, such as ctrl+space")
    *names, key = parts
    modifiers = 0
    for name in names:
        if name not in MODIFIERS:
            raise ValueError(f"unknown modifier: {name}")
        modifiers |= MODIFIERS[name]
    if key not in KEYS:
        raise ValueError(f"unknown key: {key}")
    return modifiers, KEYS[key]


def is_in_the_way(modifiers: int, key: int) -> bool:
    """Whether this shortcut would take keys that people use all the time: Shift+A, Cmd+C, Cmd+Space. It works in
    every program, so the others would not get them any more. Space needs Ctrl or Option. Anything else needs two."""
    held = [bit for bit in (MOD_CONTROL, MOD_ALT, MOD_SHIFT, MOD_WIN) if modifiers & bit]
    if key == KEYS["space"]:
        return not modifiers & (MOD_CONTROL | MOD_ALT)
    return held == [MOD_SHIFT] or len(held) < 2


def on_hotkey(call: Callable[[], None]) -> None:
    """What to do when the shortcut goes down."""
    _hotkey.on_press = call


def register_hotkey(hotkey_id: int, modifiers: int, key: int) -> bool:
    """Take a global shortcut. False when another program holds it."""
    return _hotkey.take(hotkey_id, modifiers, key)


def unregister_hotkey(_hotkey_id: int) -> None:
    _hotkey.let_go()


def key_is_down(_key: int) -> bool:
    """Whether the shortcut is still held."""
    return _hotkey.held


# ----------------------------------------------------------------- mouse and keyboard
def holds_input() -> bool:
    """Whether a mouse button or a modifier key is down right now, as in the middle of a drag."""
    if Quartz.CGEventSourceFlagsState(HID_STATE) & MODIFIER_FLAGS:
        return True
    return any(Quartz.CGEventSourceButtonState(HID_STATE, button) for button in MOUSE_BUTTONS)


def cursor_pos() -> tuple[int, int] | None:
    """Where the mouse pointer is; None when macOS will not say."""
    event = Quartz.CGEventCreate(None)
    if event is None:
        return None
    point = Quartz.CGEventGetLocation(event)
    return round(point.x), round(point.y)


def set_cursor_pos(x: int, y: int) -> None:
    """Put the pointer somewhere. Without the second call macOS ignores the user's mouse for a quarter of a second."""
    Quartz.CGWarpMouseCursorPosition((x, y))
    Quartz.CGAssociateMouseAndMouseCursorPosition(True)


def typing_picks_an_icon() -> bool:
    """Only on Windows: on a Mac a letter typed on the desktop opens nothing."""
    return False


# ----------------------------------------------------------------- windows
def _on_screen() -> list[dict[str, Any]]:
    """The windows on the screen, from the front to the back."""
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    return list(Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or ())


def _contains(bounds: Any, x: int, y: int) -> bool:
    left, top = bounds["X"], bounds["Y"]
    return left <= x < left + bounds["Width"] and top <= y < top + bounds["Height"]


def meant_for_us(kind: str) -> bool:
    """Whether the user's click or key press goes to a window of Freefall's, such as its Allow button."""
    if kind != "mouse_down":
        return foreground_window() == os.getpid()
    at = cursor_pos()
    for window in _on_screen() if at is not None else ():
        if window["kCGWindowNumber"] in _pass_through or not window.get("kCGWindowAlpha", 1):
            continue
        if _contains(window["kCGWindowBounds"], *at):
            return window["kCGWindowOwnerPID"] == os.getpid()
    return False


def foreground_window() -> int:
    """The program that gets what is typed; 0 when there is none."""
    front = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    return int(front.processIdentifier()) if front is not None else 0


def window_centre(program: int) -> tuple[int, int] | None:
    """The middle of that program's front window; None when it has none on the screen."""
    for window in _on_screen() if program else ():
        if window["kCGWindowOwnerPID"] == program and window.get("kCGWindowLayer") == 0:
            bounds = window["kCGWindowBounds"]
            return int(bounds["X"] + bounds["Width"] / 2), int(bounds["Y"] + bounds["Height"] / 2)
    return None


def restore_foreground(program: int) -> None:
    """Give keyboard focus back to the program the user was in."""
    before = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(program) if program else None
    if before is not None and program != os.getpid():
        before.activateWithOptions_(IGNORING_OTHERS)


def _window(view: int) -> Any:
    """The macOS window behind a Qt one. None while Qt draws in memory only, as in the tests."""
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.platformName() != "cocoa":
        return None
    return objc.objc_object(c_void_p=view).window()


def take_foreground(view: int) -> bool:
    """Make one of our windows the one that gets the keyboard. Returns whether it is in front afterwards."""
    window = _window(view)
    if window is None:
        return False
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    window.makeKeyAndOrderFront_(None)
    return bool(window.isKeyWindow())


def move_window(view: int, x: int, y: int) -> None:
    """Put a window's top-left corner somewhere, without resizing or activating it. macOS counts from the bottom."""
    window = _window(view)
    if window is not None:
        height = AppKit.NSScreen.screens()[0].frame().size.height
        window.setFrameTopLeftPoint_((x, height - y))


def set_click_through(view: int, on: bool) -> None:
    """Let mouse input pass through one of our windows (or stop doing so).

    While the planner is acting, a click it aims at something under our window
    must reach that thing, never our own buttons."""
    window = _window(view)
    if window is None:
        return
    window.setIgnoresMouseEvents_(on)
    (_pass_through.add if on else _pass_through.discard)(int(window.windowNumber()))


def hide_from_capture(view: int) -> bool:
    """Keep one of our windows out of screenshots, and show it on every desktop and over full-screen windows. Freefall's
    own pictures leave it out by its program (mac_pictures.py); this is for other programs that take one."""
    window = _window(view)
    if window is None:
        return False
    window.setSharingType_(NOT_SHARED)
    window.setCollectionBehavior_(EVERY_SPACE)
    window.setLevel_(ABOVE_THE_REST)
    window.setHidesOnDeactivate_(False)
    return True


def notches() -> list[tuple[float, float, float, float]]:
    """The cut-out for the camera on each display that has one: left, top, width and height."""
    found, screens = [], AppKit.NSScreen.screens() or ()
    for screen in screens:
        frame, high = screen.frame(), screen.safeAreaInsets().top
        beside = screen.auxiliaryTopLeftArea().size.width, screen.auxiliaryTopRightArea().size.width
        if high > 0 and all(beside):
            top = screens[0].frame().size.height - frame.origin.y - frame.size.height
            found.append((frame.origin.x + beside[0], top, frame.size.width - sum(beside), high))
    return found


def animations_on() -> bool:
    """Whether the user wants things to move: "Reduce motion" in the accessibility settings is off."""
    return not AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()
