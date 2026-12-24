"""Takes a picture of the desktop without making it stutter.

Windows holds back everything on the screen while it copies from it. Upstream copies a display in one go: on two
displays that stopped the desktop for 13 to 25 ms, three times a second for as long as Freefall worked. Copied in
strips with a short rest in between, no stop is longer than a few milliseconds.
"""

from __future__ import annotations

import ctypes
import sys
import time
from collections.abc import Callable, Iterator
from ctypes import wintypes
from typing import Any, Protocol

from freefall.capture import backends
from freefall.capture.backends import CaptureError, downscale
from freefall.types import DisplayGeometry
from PIL import Image

STRIP_PIXELS = 400_000  # one copy: about 3 ms on a laptop's RTX 3070 Ti
REST_S = 0.004  # a frame at 240 Hz, so that the desktop gets one in between
SRCCOPY = 0x00CC0020
BYTES_PER_PIXEL = 4


class Copier(Protocol):
    def copy(self, top: int, rows: int) -> None: ...
    def pixels(self) -> bytes: ...
    def close(self) -> None: ...


class _BitmapInfo(ctypes.Structure):
    """BITMAPINFOHEADER"""

    _fields_ = [
        ("size", wintypes.DWORD),
        ("width", wintypes.LONG),
        ("height", wintypes.LONG),
        ("planes", wintypes.WORD),
        ("bit_count", wintypes.WORD),
        ("compression", wintypes.DWORD),
        ("image_size", wintypes.DWORD),
        ("x_per_meter", wintypes.LONG),
        ("y_per_meter", wintypes.LONG),
        ("colours_used", wintypes.DWORD),
        ("colours_important", wintypes.DWORD),
    ]


def _windows() -> tuple[Any, Any]:
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    number, handle, dc = ctypes.c_int, wintypes.HANDLE, wintypes.HDC
    for function, gives, takes in (
        (user32.GetDC, dc, [wintypes.HWND]),
        (user32.ReleaseDC, number, [wintypes.HWND, dc]),
        (gdi32.CreateCompatibleDC, dc, [dc]),
        (gdi32.DeleteDC, wintypes.BOOL, [dc]),
        (gdi32.SelectObject, handle, [dc, handle]),
        (gdi32.DeleteObject, wintypes.BOOL, [handle]),
        (gdi32.GdiFlush, wintypes.BOOL, []),
        (gdi32.BitBlt, wintypes.BOOL, [dc, number, number, number, number, dc, number, number, wintypes.DWORD]),
        (
            gdi32.CreateDIBSection,
            handle,
            [dc, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), handle, wintypes.DWORD],
        ),
    ):
        function.restype, function.argtypes = gives, takes
    return user32, gdi32


class ScreenCopier:
    """Copies parts of one rectangle of the desktop into memory."""

    def __init__(self, x: int, y: int, width: int, height: int) -> None:
        self._user32, self._gdi32 = _windows()
        self._x, self._y, self._width = x, y, width
        self._bytes = width * height * BYTES_PER_PIXEL
        self._bitmap = self._before = self._memory = None
        self._bits = ctypes.c_void_p()
        self._screen = self._user32.GetDC(None)
        try:
            if not self._screen:
                raise CaptureError("the screen cannot be read")
            self._memory = self._gdi32.CreateCompatibleDC(self._screen)
            top_down = _BitmapInfo(ctypes.sizeof(_BitmapInfo), width, -height, 1, 8 * BYTES_PER_PIXEL)
            self._bitmap = self._gdi32.CreateDIBSection(
                self._screen, ctypes.byref(top_down), 0, ctypes.byref(self._bits), None, 0
            )
            if not self._memory or not self._bitmap:
                raise CaptureError("no memory for a picture of the screen")
            self._before = self._gdi32.SelectObject(self._memory, self._bitmap)
        except CaptureError:
            self.close()
            raise

    def copy(self, top: int, rows: int) -> None:
        source = (self._screen, self._x, self._y + top)
        if not self._gdi32.BitBlt(self._memory, 0, top, self._width, rows, *source, SRCCOPY):
            raise CaptureError("Windows did not let the screen be read")  # locked, or a question from Windows itself
        self._gdi32.GdiFlush()

    def pixels(self) -> bytes:
        return ctypes.string_at(self._bits, self._bytes)

    def close(self) -> None:
        if self._before:
            self._gdi32.SelectObject(self._memory, self._before)
        if self._bitmap:
            self._gdi32.DeleteObject(self._bitmap)
        if self._memory:
            self._gdi32.DeleteDC(self._memory)
        if self._screen:
            self._user32.ReleaseDC(None, self._screen)
        self._bitmap = self._before = self._memory = self._screen = None


def strips(width: int, height: int) -> Iterator[tuple[int, int]]:
    """(top, rows) of each strip, from the top down."""
    rows = max(1, STRIP_PIXELS // max(1, width))
    for top in range(0, height, rows):
        yield top, min(rows, height - top)


class StripBackend:
    """Upstream's interface for taking pictures."""

    name = "strips"

    def __init__(
        self,
        copier: Callable[[int, int, int, int], Copier] = ScreenCopier,
        rest: Callable[[float], None] = time.sleep,
    ) -> None:
        self._copier, self._rest = copier, rest

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        width, height = int(display.width_pt), int(display.height_pt)
        copier = self._copier(int(display.x), int(display.y), width, height)
        try:
            for top, rows in strips(width, height):
                if top:
                    self._rest(REST_S)
                copier.copy(top, rows)
            picture = Image.frombytes("RGB", (width, height), copier.pixels(), "raw", "BGRX")
        finally:
            copier.close()
        return downscale(picture, max_edge)


def make_backend(prefer: str = "auto") -> Any:
    if sys.platform == "win32":
        return StripBackend()
    if sys.platform == "darwin":
        from .mac_pictures import MacBackend

        return MacBackend()
    return backends.make_backend(prefer)
