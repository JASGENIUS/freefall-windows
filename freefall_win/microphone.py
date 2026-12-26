"""The microphone on Windows, through PortAudio. mac_microphone.py is the same for a Mac."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

_audio_system = threading.Lock()  # PortAudio does not take opening and closing from two threads at once


class Microphone:
    """Open until `close`. `on_sound` gets every piece of 16-bit mono sound, on the sound system's own thread."""

    def __init__(self, on_sound: Callable[[bytes], None], rate_hz: int, piece: int = 0) -> None:
        import sounddevice

        def heard(data: Any, _frames: int, _time: Any, _status: Any) -> None:
            on_sound(bytes(data))

        with _audio_system:
            self._stream = sounddevice.RawInputStream(
                samplerate=rate_hz, channels=1, dtype="int16", blocksize=piece, callback=heard
            )
            try:
                self._stream.start()
            except Exception:
                self._stream.close()
                raise

    def close(self) -> None:
        with _audio_system:
            self._stream.stop()
            self._stream.close()


def warm_up() -> None:
    import sounddevice  # noqa: F401 - importing it starts the audio system, the slow part of the first recording
