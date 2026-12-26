"""Opens the real microphone and lets go of it again and again, at all kinds of moments. Letting go once hung for good.

python microphone.py freefall 60     the way Freefall does it on a Mac
python microphone.py portaudio 60    the way it did until 2026-12-25
"""

import sys
import time

from freefall_win import mac_microphone, microphone

RATE_HZ = 24000


def main() -> int:
    kind, times = sys.argv[1], int(sys.argv[2])
    make = {"freefall": mac_microphone, "portaudio": microphone}[kind].Microphone
    heard_in, opening, closing = 0, 0.0, 0.0
    for number in range(times):
        sizes: list[int] = []
        began = time.monotonic()
        opened = make(lambda piece, into=sizes: into.append(len(piece)), RATE_HZ)
        ready = time.monotonic()
        time.sleep(number % 12 * 0.04)  # from at once to half a second
        let_go = time.monotonic()
        opened.close()
        done = time.monotonic()
        opening, closing, heard_in = max(opening, ready - began), max(closing, done - let_go), heard_in + bool(sizes)
    print(f"{kind}: {times} times, heard in {heard_in}, slowest to open {opening:.2f} s, to close {closing:.2f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
