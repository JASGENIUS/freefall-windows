"""Headless check of the Claude Code route: a session, then one request handled by `claude -p`."""

import sys
import time
from pathlib import Path

from freefall_win import brainproc
from freefall_win.claude_engine import ClaudeRun
from freefall_win.session import SessionConfig
from freefall_win.session_runner import SessionRunner


def main() -> int:
    mode, task, work = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    handle = brainproc.start(brainproc.BrainSpec("fake:demo"), work)
    seen = []

    def sink(event):
        seen.append(event)
        print(f"  {event.kind:10} {event.text[:300]!r}", flush=True)

    runner = SessionRunner(
        SessionConfig(handle.url, handle.owner_token, mode, mode == "drive", display=1), sink
    ).start()
    try:
        time.sleep(2.5)
        started = time.monotonic()
        run = ClaudeRun(task, handle.port, work / "claude", sink).start()
        while run.running and time.monotonic() - started < 240:
            time.sleep(0.5)
        print(f"claude took {time.monotonic() - started:.1f}s")
        run.stop()
    finally:
        runner.close()
        brainproc.stop(handle)
    return 0 if any(e.kind == "say" for e in seen) else 1


if __name__ == "__main__":
    raise SystemExit(main())
