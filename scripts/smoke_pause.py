"""Headless check of pausing with the real brain: a made-up key press lands while a line runs.

Nothing reaches Windows. Input goes to a list, and the user's keyboard is not watched, so this can run
while the computer is in use.
"""

import asyncio
import os
import sys
import time
from pathlib import Path

from freefall.act.interrupt import UserInputMonitor

from freefall_win import brainproc
from freefall_win import session as session_module
from freefall_win.pointer_loan import PointerLoan
from freefall_win.session import SessionConfig
from freefall_win.session_runner import SessionRunner

KEY_A = 0x41


class Recorder:
    max_type_chars = None

    def __init__(self) -> None:
        self.events: list[str] = []

    def post(self, event) -> None:
        self.events.append(event.kind)


class HandFedMonitor(UserInputMonitor):
    made: "HandFedMonitor"

    def start(self):
        HandFedMonitor.made = self
        return self

    def stop(self):
        pass


def main() -> int:
    posted, seen = Recorder(), []
    session_module.make_input_backend = lambda live: posted
    session_module.UserInputMonitor = HandFedMonitor
    session_module.PointerLoan = lambda: PointerLoan(lambda: (0, 0), lambda _x, _y: None)
    handle = brainproc.start(brainproc.BrainSpec("fake:demo"), Path(sys.argv[1]))
    os.environ["FREEFALL_PORT"] = str(handle.port)
    from freefall.mcp import Bridge

    def sink(event):
        seen.append(event.kind)
        print(f"  {time.monotonic() - began:5.1f}s {event.kind:9} {event.text[:150]}", flush=True)

    began = time.monotonic()
    cfg = SessionConfig(handle.url, handle.owner_token, "drive", True, confirmations=False, resumes=True)
    runner = SessionRunner(cfg, sink).start()

    async def drive() -> tuple[list[str], list[str]]:
        bridge = Bridge()
        first = asyncio.create_task(bridge.call("act", lines=["wait 3000", 'type "never typed"', "press return"]))
        await asyncio.sleep(1.0)
        for _ in range(3):  # the user types for a second
            HandFedMonitor.made.handle("key_down", KEY_A, False)
            await asyncio.sleep(0.4)
        cut_short = await first
        before = len(posted.events)
        await bridge.call("observe")
        await asyncio.sleep(0.6)  # a planner thinks before it goes on
        carried_on = await bridge.call("act", lines=["wait 100", "press a"])
        print("input after the pause:", posted.events[before:])
        return cut_short, carried_on

    try:
        time.sleep(2.0)
        cut_short, carried_on = asyncio.run(drive())
        print("cut short: ", cut_short, "\ncarried on:", carried_on)
    finally:
        runner.close()
        brainproc.stop(handle)
    ok = "unicode" not in posted.events and "key_down" in posted.events and "paused" in seen and "resumed" in seen
    print("OK" if ok and "stopped" not in seen else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
