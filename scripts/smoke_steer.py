"""Headless check of talking to a running task: the real app, brain and Claude Code, on a drawn screen.

Nothing reaches Windows: input goes to a list, the screen is a drawing, no microphone is opened. It uses the
Claude plan for two short tasks. Usage: smoke_steer.py WORK_FOLDER ["first request" "said meanwhile" ...]
"""

import os
import sys
import time
from pathlib import Path

work = Path(sys.argv[1])
os.environ.update(APPDATA=str(work / "roaming"), LOCALAPPDATA=str(work / "local"), QT_QPA_PLATFORM="offscreen")

from freefall.act.interrupt import UserInputMonitor
from PIL import Image, ImageDraw
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from freefall_win import brainproc, claude_engine, events, settings
from freefall_win import controller as controller_module
from freefall_win import session as session_module
from freefall_win.pointer_loan import PointerLoan

SAID = sys.argv[2:] or ["draw a house in the paint window that is open", "no make it a boat", "then open notepad"]
GAP_S = 5.0  # between two things said
LIMIT_S = 85.0


class Recorder:
    max_type_chars = None

    def __init__(self) -> None:
        self.events: list[str] = []

    def post(self, event) -> None:
        self.events.append(event.kind)


class Drawing:
    name = "drawing"

    def grab(self, _display, max_edge):
        image = Image.new("RGB", (max_edge, max_edge * 9 // 16), (243, 243, 243))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, max_edge, 28), fill=(255, 255, 255))
        draw.text((12, 8), "Untitled - Paint", fill=(0, 0, 0))
        for index, colour in enumerate(("black", "red", "green", "blue", "yellow", "brown")):
            draw.rectangle((600 + index * 34, 50, 626 + index * 34, 76), fill=colour)
        draw.rectangle((100, 120, max_edge - 100, 680), fill="white", outline=(160, 160, 160))
        return image


class NoMonitor(UserInputMonitor):
    def start(self):
        return self

    def stop(self):
        pass


def with_its_own_lock() -> None:
    """The brain lets one Freefall act at a time, by a lock in the home folder. This run touches nothing,
    so it uses a home of its own and does not stand in the way of the Freefall that is in use."""
    for_brain, for_claude = brainproc.child_environment, claude_engine.mcp_config

    def environment(*args) -> dict[str, str]:
        return for_brain(*args) | {"USERPROFILE": str(work)}

    def config(python, port) -> dict:
        made = for_claude(python, port)
        made["mcpServers"][claude_engine.MCP_SERVER]["env"]["USERPROFILE"] = str(work)
        return made

    brainproc.child_environment, claude_engine.mcp_config = environment, config


def main() -> int:
    posted = Recorder()
    with_its_own_lock()
    session_module.win32.typing_picks_an_icon = lambda: False
    session_module.make_input_backend = lambda live: posted
    session_module.make_backend = lambda _name: Drawing()
    session_module.UserInputMonitor = NoMonitor
    session_module.PointerLoan = lambda: PointerLoan(lambda: (0, 0), lambda _x, _y: None)
    controller_module.voice.warm = lambda _model: None
    controller_module.Controller._register_hotkey = lambda _self: None
    settings.save(
        settings.Settings(
            planner="claude", mode="drive", drive_consent=True, accepted_planners=("claude",), confirmations=False
        )
    )
    app = QApplication([])
    ctl = controller_module.Controller(app)
    began, seen, left = time.monotonic(), [], SAID[1:]

    def show(_generation, event) -> None:
        if event.kind in (events.POINTER, events.LABEL):
            return
        seen.append(event)
        note = f" [{str(event.data['error'])[:40]}]" if event.data.get("error") else ""
        print(
            f"{time.monotonic() - began:5.1f}s {event.kind:9} {event.text[:110]} {event.data.get('number', '')}{note}"
        )
        if event.kind == events.COMMAND and left and len(left) == len(SAID) - 1:
            QTimer.singleShot(300, speak)

    def speak() -> None:
        if left:
            words = left.pop(0)
            print(f"{time.monotonic() - began:5.1f}s USER      {words}")
            ctl._overheard_while_busy(words, True, False)
            QTimer.singleShot(int(GAP_S * 1000), speak)

    def finished() -> None:
        idle = not ctl._busy and not ctl._spoken_due and not left and any(e.kind == events.SAY for e in seen)
        if idle or time.monotonic() - began > LIMIT_S:
            watch.stop()
            print(f"{time.monotonic() - began:5.1f}s over; still waiting: {ctl._meanwhile.waiting}")
            ctl.quit()

    ctl.incoming.connect(show)
    watch = QTimer()
    watch.timeout.connect(finished)
    watch.start(200)
    ctl.start(SAID[0])
    app.exec()
    decisions = [event.text for event in seen if event.kind == events.DECIDED]
    print("decided:", decisions, "| answers:", sum(event.kind == events.SAY for event in seen))
    return 0 if len(decisions) >= len(SAID) - 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
