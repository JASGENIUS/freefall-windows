"""Headless check: start a brain, open a session, send one request, print what comes back."""

import sys
import time
from pathlib import Path

from freefall_win import brainproc
from freefall_win.session import SessionConfig
from freefall_win.session_runner import SessionRunner


def main() -> int:
    provider, mode, text, seconds = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
    handle = brainproc.start(brainproc.BrainSpec(provider), Path(sys.argv[5]))
    print(f"brain on {handle.port}", flush=True)
    seen = []

    def sink(event):
        seen.append(event)
        print(f"  {event.kind:10} {event.text[:110]!r} {event.data if event.data else ''}", flush=True)

    runner = SessionRunner(SessionConfig(handle.url, handle.owner_token, mode, mode == "drive"), sink).start()
    try:
        time.sleep(2.5)
        if text:
            runner.submit(text)
        time.sleep(seconds)
    finally:
        runner.close()
        brainproc.stop(handle)
    return 0 if any(e.kind == "connected" for e in seen) else 1


if __name__ == "__main__":
    raise SystemExit(main())
