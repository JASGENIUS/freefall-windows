"""What Freefall's windows in the notch do while another program goes full screen and back: full_screen.py FOLDER [VIDEO].

Another program (this file again, with "other") opens one plain window and makes it full screen. Meanwhile this one
writes down where macOS has Freefall's windows, in which order, and what the screen says about its notch. On a Mac
without a notch one is made up. VIDEO: also film the top of the screen, for GitHub's Macs, where that is allowed."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

import AppKit
import Quartz

WIDE, HIGH = 185.0, 32.0
FULL_AFTER_S, FULL_FOR_S, BACK_FOR_S = 1.2, 2.4, 2.0
LASTS_S = FULL_AFTER_S + FULL_FOR_S + BACK_FOR_S


def other() -> None:
    """The program that goes full screen: one green window, then gone."""
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(0)
    style = 1 | 2 | 8  # titled, closable, resizable
    window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        ((300, 200), (700, 450)), style, 2, False
    )
    window.setCollectionBehavior_(1 << 7)  # may go full screen
    window.setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.2, 0.6, 0.4, 1))
    window.setTitle_("A window that goes full screen")
    window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)
    began, steps = time.monotonic(), [FULL_AFTER_S, FULL_AFTER_S + FULL_FOR_S]
    while time.monotonic() - began < LASTS_S + 0.8:
        event = app.nextEventMatchingMask_untilDate_inMode_dequeue_(
            0xFFFFFFFFFFFFFFFF, AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.01), AppKit.NSDefaultRunLoopMode, True
        )
        if event is not None:
            app.sendEvent_(event)
        if steps and time.monotonic() - began > steps[0]:
            steps.pop(0)
            print(f"{time.time():.3f} toggles", flush=True)
            window.toggleFullScreen_(None)


class HighSpace:
    """A space of its own above all others, as other programs for the notch have it. Not in Apple's documentation."""

    def __init__(self) -> None:
        self.lib = ctypes.CDLL("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight")
        self.lib.SLSMainConnectionID.restype = ctypes.c_int
        self.lib.SLSSpaceCreate.restype = ctypes.c_uint64
        self.me = self.lib.SLSMainConnectionID()
        self.space = self.lib.SLSSpaceCreate(self.me, 1, None)
        self.lib.SLSSpaceSetAbsoluteLevel(self.me, ctypes.c_uint64(self.space), 2147483647)
        self.lib.SLSShowSpaces(self.me, self._array([self.space]))

    @staticmethod
    def _array(numbers: list[int]) -> ctypes.c_void_p:
        import objc

        array = AppKit.NSArray.arrayWithArray_([AppKit.NSNumber.numberWithUnsignedLongLong_(n) for n in numbers])
        HighSpace.kept = array
        return ctypes.c_void_p(objc.pyobjc_id(array))

    def add(self, window: int) -> None:
        numbers = self._array([window])
        kept = HighSpace.kept
        self.lib.SLSSpaceAddWindowsAndRemoveFromSpaces(self.me, ctypes.c_uint64(self.space), numbers, 7)
        del kept


def main() -> int:
    out, film = Path(sys.argv[1]), "video" in sys.argv
    ways = [w for w in sys.argv[2:] if w != "video"] or ["now"]
    out.mkdir(parents=True, exist_ok=True)
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from freefall_win import mac

    app = QApplication([])
    mac.start_up()  # after Qt, as in main.py: Qt makes a normal program of it, and those are not shown over full screen
    from freefall_win.ui import notch, theme
    from freefall_win.ui.hud import Hud
    from freefall_win.ui.listening_pill import AWAKE, Pills

    theme.dress(app)
    screen = QGuiApplication.primaryScreen()
    middle, real = screen.geometry().width() / 2, mac.notches()
    if not real:
        mac.notches = lambda: [(middle - WIDE / 2, 0.0, WIDE, HIGH)]
    print("kind of program", AppKit.NSApplication.sharedApplication().activationPolicy(), "(1: menu bar only)")
    print(
        "notch", real or "made up", "screen", screen.geometry().getRect(), "room", screen.availableGeometry().getRect()
    )
    if film:
        hide = mac.hide_from_capture

        def seen(view: int) -> bool:
            done = hide(view)
            mac._window(view).setSharingType_(1)
            return done

        mac.hide_from_capture = seen

    me, began = os.getpid(), 0.0
    names: dict[int, str] = {}

    def state() -> tuple:
        shown = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0) or ()
        ours, bars = [], []
        for n, w in enumerate(shown):
            b = w["kCGWindowBounds"]
            place = tuple(round(b[k]) for k in ("X", "Y", "Width", "Height"))
            if w["kCGWindowOwnerPID"] == me and place[2] > 40:
                ours.append((names.get(w["kCGWindowNumber"], "?"), place, round(w.get("kCGWindowAlpha", 1), 1)))
            elif w["kCGWindowOwnerName"] in ("Window Server", "Dock") and w["kCGWindowLayer"] >= 20 and place[1] < 40:
                bars.append((w["kCGWindowOwnerName"][:4], w["kCGWindowLayer"], place, "over" if not ours else "under"))
        main_screen = AppKit.NSScreen.screens()[0]
        room = main_screen.visibleFrame()
        gap = main_screen.frame().size.height - room.origin.y - room.size.height
        return (
            tuple(ours),
            tuple(bars),
            ("gap", gap, "notch", tuple(mac.notches()), "qt", screen.availableGeometry().y()),
        )

    def watch(name: str, each) -> None:
        nonlocal began
        moved, covered, seen_for, at = 0, 0.0, 0.0, time.time()
        video = None
        if film:
            path = out / f"full-{name}.mov"
            wide = f"-R{middle - 260:.0f},0,520,120"
            video = subprocess.Popen(["/usr/sbin/screencapture", "-x", "-v", f"-V{LASTS_S + 1:.0f}", wide, str(path)])
            time.sleep(0.7)
        there = subprocess.Popen([sys.executable, __file__, "other"], stdout=subprocess.PIPE, text=True)
        began, before = time.time(), None
        while time.time() - began < LASTS_S + 1.4:
            QApplication.processEvents()
            each()
            now, passed, at = state(), time.time() - at, time.time()
            order = [window[0] for window in now[0]]  # the front one first
            if "shape" in order and order[-1] != "?" and len(order) > 1:
                seen_for += passed
                covered += passed if order[0] == "shape" else 0.0
            if now != before:
                changes = [str(part) for part, old in zip(now, before or (None,) * 3, strict=True) if part != old]
                print(f"  {time.time() - began:5.2f} {' | '.join(changes)}", flush=True)
                before, moved = now, moved + 1
            time.sleep(0.004)
        for line in there.communicate()[0].splitlines():
            at, _, what = line.partition(" ")
            print(f"  other program {what} at {float(at) - began:.2f}")
        if video:
            video.wait(20)
        print(f"{name}: {moved} changes, the words were covered for {covered:.2f} s of {seen_for:.2f} s", flush=True)

    shape = notch.Shape.shared()
    for turn, way in enumerate(ways, 1):
        card, pills = Hud(), Pills()
        card.set_screen(screen.availableGeometry())
        card._knows_how_to_stop = True
        high = HighSpace() if way == "space" else None

        def number(window, name: str, way: str = way, high=high) -> None:
            its = mac._window(int(window.winId()))
            names[int(its.windowNumber())] = name
            if way == "calm":
                its.setStyleMask_(its.styleMask() | 1 << 7)  # does not activate its program
            if way == "above" and name != "shape":
                its.setLevel_(its.level() + 1)  # one level over the black shape
            if way == "child" and name != "shape":
                mac._window(int(shape.winId())).addChildWindow_ordered_(its, 1)  # AppKit keeps it over its parent
            print(
                "  window", name, "style", hex(its.styleMask()), "behaviour", hex(its.collectionBehavior()), its.level()
            )
            if high:
                high.add(int(its.windowNumber()))

        card.show_busy("Thinking")
        card.show_action("Clicking", 3)
        number(card, "card"), number(shape, "shape")
        print(f"== {way}: at work")
        watch(f"{turn}-{way}-work", lambda: None)
        card.hide()
        pills.show([screen], AWAKE, "freefall")
        number(pills.all[0], "sign"), number(shape, "shape")
        last = [time.time()]

        def sync(pills: Pills = pills, last: list[float] = last) -> None:
            if time.time() - last[0] > 0.3:  # as the timer in speech_control.py does
                last[0] = time.time()
                pills.show([screen], AWAKE, "freefall")

        print(f"== {way}: listening")
        watch(f"{turn}-{way}-listen", sync)
        pills.hide()
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["other"]:
        other()
    else:
        raise SystemExit(main())
