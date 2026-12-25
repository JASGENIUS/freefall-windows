"""Freefall's windows in a notch on the real menu bar of a Mac: notch.py FOLDER. GitHub's Macs have no notch, so it is
made up, and drawn as a black window. Everything else is real: where macOS puts the windows, which one is in front, and
which one gets a click. For once the windows can be seen on pictures of the screen."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import AppKit
import Quartz
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from freefall_win import mac, protocol, settings

WIDE, HIGH = 185.0, 32.0
LAYER = 25  # one above the menu bar
problems: list[str] = []


def check(what: str, good: bool, detail: object = "") -> None:
    print("ok  " if good else "FAIL", what, detail, flush=True)
    if not good:
        problems.append(what)


def run_for(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.004)


def ours() -> list[dict]:
    """This program's windows, from the front to the back."""
    options = Quartz.kCGWindowListOptionOnScreenOnly
    shown = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or ()
    return [w for w in shown if w["kCGWindowOwnerPID"] == os.getpid()]


def box(window: dict) -> tuple[int, ...]:
    return tuple(int(window["kCGWindowBounds"][side]) for side in ("X", "Y", "Width", "Height"))


def hit(x: float, y: float) -> int:
    """The number of the window that gets a click there."""
    top = AppKit.NSScreen.screens()[0].frame().size.height
    return AppKit.NSWindow.windowNumberAtPoint_belowWindowWithWindowNumber_((x, top - y), 0)


def can_be_seen(hide: Callable[[int], bool]) -> Callable[[int], bool]:
    def hide_but_not_from_pictures(view: int) -> bool:
        hidden = hide(view)
        mac._window(view).setSharingType_(1)  # NSWindowSharingReadOnly
        return hidden

    return hide_but_not_from_pictures


def main() -> int:
    out = Path(sys.argv[1])
    mac.start_up()
    app = QApplication([])
    from freefall_win.ui import notch, theme
    from freefall_win.ui.hud import Hud
    from freefall_win.ui.prompt_bar import PromptBar

    check("without a notch there is none", mac.notches() == [], mac.notches())
    screen = QGuiApplication.primaryScreen()
    middle = screen.geometry().width() / 2
    mac.notches = lambda: [(middle - WIDE / 2, 0.0, WIDE, HIGH)]
    mac.hide_from_capture = can_be_seen(mac.hide_from_capture)
    theme.dress(app)
    area: QRect = screen.availableGeometry()
    print("screen", screen.geometry().getRect(), "room", area.getRect(), "scale", screen.devicePixelRatio())

    def look(name: str) -> None:
        os.system(f"/usr/sbin/screencapture -x -R{middle - 380:.0f},0,760,230 '{out}/on-the-menu-bar-{name}.png'")

    current = settings.Settings(planner="claude", mode=protocol.MODE_DRIVE, drive_consent=True)
    bar, card, shape = PromptBar(), Hud(), notch.Shape.shared()
    bar.show_settings(current)
    card.set_screen(area)
    look("rest")

    bar.open(area)
    for n in range(4):
        run_for(0.05)
        look(f"growing-{n}")
    run_for(0.6)
    look("ask")
    windows = ours()
    numbers = [w["kCGWindowNumber"] for w in windows]
    bar_number = mac._window(int(bar.winId())).windowNumber()
    shape_number = mac._window(int(shape.winId())).windowNumber()
    check("the bar is over the menu bar", box(windows[0])[1] == 0 and windows[0]["kCGWindowLayer"] == LAYER, windows)
    check("the bar is in front of its shape", numbers[:2] == [bar_number, shape_number], numbers)
    check("it is in the middle", abs(box(windows[0])[0] + box(windows[0])[2] / 2 - middle) <= 1, box(windows[0]))
    check("a click on its black goes to the bar", hit(middle + 200, 60) == bar_number, hit(middle + 200, 60))
    check("a click beside the notch too", hit(middle - 100, 5) == bar_number, hit(middle - 100, 5))
    check("a click below it does not", hit(middle, 120) not in (bar_number, shape_number), hit(middle, 120))

    bar.close_bar()
    card._knows_how_to_stop = True
    card.show_busy("Thinking")
    card.show_action("Clicking", 3)
    run_for(0.6)
    look("working")
    check("while it works clicks go through it", hit(middle - 110, 16) not in numbers, hit(middle - 110, 16))
    card.show_confirm("c", "Move 14 files from Downloads to the Trash", 42)
    run_for(0.6)
    look("question")
    card_number = mac._window(int(card.winId())).windowNumber()
    place = card.allow_button.mapToGlobal(card.allow_button.rect().center())
    check("a click on Allow goes to the card", hit(place.x(), place.y()) == card_number, (place.x(), place.y()))
    card.show_result("Done", "Your downloads are sorted by date. The newest is a PDF from this morning.", "done")
    run_for(0.6)
    look("done")
    began, used = time.monotonic(), time.process_time()
    for _ in range(10):
        card.show_listening()
        run_for(0.3)
        card.show_result("Done", "Your downloads are sorted.", "done")
        run_for(0.3)
    share = (time.process_time() - used) / (time.monotonic() - began)
    print(f"twenty movements in {time.monotonic() - began:.1f} s used {100 * share:.0f} % of one core")
    card.hide()
    run_for(0.6)
    check("at rest there is no window", ours() == [], [box(w) for w in ours()])
    print("problems:", problems or "none")
    return bool(problems)


if __name__ == "__main__":
    raise SystemExit(main())
