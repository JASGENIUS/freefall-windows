"""The microphone on a Mac, through Apple's audio queues. microphone.py is the same for Windows.

Not through PortAudio: on a Mac, closing its microphone can wait forever. macOS tells PortAudio from inside its sound
thread that the microphone runs, PortAudio asks a question back, and that needs what the closing thread holds, which
itself waits for the sound thread. Freefall froze that way on 2026-12-25.
"""

from __future__ import annotations

import ctypes
import functools
import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger("freefall_win")

AUDIO_TOOLBOX = "/System/Library/Frameworks/AudioToolbox.framework/AudioToolbox"
LINEAR_PCM = int.from_bytes(b"lpcm", "big")
SIGNED_AND_PACKED = 1 << 2 | 1 << 3
SAMPLE_BYTES = 2
PIECE_S = 0.02  # how much sound comes at a time, when nobody asks for a size
WAITING_PIECES = 25  # empty ones macOS holds: half a second in which Freefall may be busy and nothing said is lost


_open: set[Any] = set()  # macOS calls into these: they have to stay until it is done with them


class _Format(ctypes.Structure):
    _fields_ = (
        ("rate_hz", ctypes.c_double),
        ("format", ctypes.c_uint32),
        ("flags", ctypes.c_uint32),
        ("packet_bytes", ctypes.c_uint32),
        ("packet_frames", ctypes.c_uint32),
        ("frame_bytes", ctypes.c_uint32),
        ("channels", ctypes.c_uint32),
        ("channel_bits", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
    )


class _Piece(ctypes.Structure):
    """The start of Apple's AudioQueueBuffer. The rest is not needed."""

    _fields_ = (("capacity", ctypes.c_uint32), ("data", ctypes.c_void_p), ("size", ctypes.c_uint32))


_PieceRef = ctypes.POINTER(_Piece)
_Heard = ctypes.CFUNCTYPE(
    None, ctypes.c_void_p, ctypes.c_void_p, _PieceRef, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p
)


@functools.cache
def _tools() -> Any:
    tools, queue = ctypes.CDLL(AUDIO_TOOLBOX), ctypes.c_void_p
    tools.AudioQueueNewInput.argtypes = [
        ctypes.POINTER(_Format), _Heard, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
        ctypes.POINTER(queue),
    ]  # fmt: skip
    tools.AudioQueueAllocateBuffer.argtypes = [queue, ctypes.c_uint32, ctypes.POINTER(_PieceRef)]
    tools.AudioQueueEnqueueBuffer.argtypes = [queue, _PieceRef, ctypes.c_uint32, ctypes.c_void_p]
    tools.AudioQueueStart.argtypes = [queue, ctypes.c_void_p]
    tools.AudioQueueStop.argtypes = tools.AudioQueueDispose.argtypes = [queue, ctypes.c_ubyte]
    return tools


def _check(status: int) -> None:
    if status:
        raise OSError(f"macOS gave error {status}")


class Microphone:
    """Open until `close`. `on_sound` gets every piece of 16-bit mono sound, on a thread of the sound system."""

    def __init__(self, on_sound: Callable[[bytes], None], rate_hz: int, piece: int = 0) -> None:
        self._on_sound = on_sound
        self._closing = False
        self._callback = _Heard(self._heard)
        self._queue = ctypes.c_void_p()
        sound = _Format(rate_hz, LINEAR_PCM, SIGNED_AND_PACKED, SAMPLE_BYTES, 1, SAMPLE_BYTES, 1, 8 * SAMPLE_BYTES, 0)
        _check(_tools().AudioQueueNewInput(sound, self._callback, None, None, None, 0, self._queue))
        _open.add(self)
        try:
            for _ in range(WAITING_PIECES):
                empty = _PieceRef()
                size = (piece or round(rate_hz * PIECE_S)) * SAMPLE_BYTES
                _check(_tools().AudioQueueAllocateBuffer(self._queue, size, empty))
                _check(_tools().AudioQueueEnqueueBuffer(self._queue, empty, 0, None))
            _check(_tools().AudioQueueStart(self._queue, None))
        except OSError:
            self.close()
            raise

    def _heard(self, _ours: Any, queue: int, piece: Any, _when: Any, _packets: int, _about: Any) -> None:
        if self._closing:
            return
        try:
            self._on_sound(ctypes.string_at(piece.contents.data, piece.contents.size))
        except Exception:  # an error may not go on into macOS
            log.exception("microphone: a piece of sound could not be handled")
        _tools().AudioQueueEnqueueBuffer(queue, piece, 0, None)  # it refuses while it is being closed, which is fine

    def close(self) -> None:
        self._closing = True
        _tools().AudioQueueStop(self._queue, 1)
        _tools().AudioQueueDispose(self._queue, 1)
        _open.discard(self)


def warm_up() -> None:
    _tools()
