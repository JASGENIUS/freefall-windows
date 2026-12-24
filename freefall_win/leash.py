"""Runs a command for only as long as the program that started this one is there.

Windows can tie two programs together by itself; a Mac cannot. So on a Mac this stands in between: when Freefall is
gone, also after a crash, its end of the pipe closes, and this ends the command. Run as a file, with the command after
it. It may import nothing but the standard library.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading

END_LIMIT_S = 3.0


def main(command: list[str]) -> int:
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    signal.signal(signal.SIGTERM, lambda *_: process.terminate())

    def wait_for_the_end() -> None:
        os.read(sys.stdin.fileno(), 1)  # nothing is ever written: this returns when the other end is gone
        process.terminate()
        try:
            process.wait(END_LIMIT_S)
        except subprocess.TimeoutExpired:
            process.kill()

    threading.Thread(target=wait_for_the_end, daemon=True).start()
    return process.wait()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
