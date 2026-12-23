"""Headless check of Drive through the MCP control channel: one pointer move, then back."""

import asyncio
import os
import sys
import time
from pathlib import Path

from freefall.capture.displays import cursor_position

from freefall_win import brainproc
from freefall_win.session import SessionConfig
from freefall_win.session_runner import SessionRunner


def main() -> int:
    handle = brainproc.start(brainproc.BrainSpec("fake:demo"), Path(sys.argv[1]))
    os.environ["FREEFALL_PORT"] = str(handle.port)
    from freefall.mcp import Bridge

    def sink(event):
        print(f"  {event.kind:10} {event.text[:100]!r} {event.data if event.data else ''}", flush=True)

    runner = SessionRunner(SessionConfig(handle.url, handle.owner_token, "drive", True), sink).start()
    before = cursor_position()
    try:
        time.sleep(2.5)

        async def drive():
            bridge = Bridge()
            seen = await bridge.call("observe")
            print("observe:", {k: (len(v) if k == "jpeg" else v) for k, v in seen.items() if k != "tasks"})
            print("act:", await bridge.call("act", lines=["move 640 360"]))

        asyncio.run(drive())
        time.sleep(1.0)
        after = cursor_position()
        print("cursor before", before, "after", after)
    finally:
        import ctypes

        ctypes.windll.user32.SetCursorPos(int(before[0]), int(before[1]))
        runner.close()
        brainproc.stop(handle)
    return 0 if after != before else 1


if __name__ == "__main__":
    raise SystemExit(main())
