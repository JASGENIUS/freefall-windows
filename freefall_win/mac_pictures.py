"""Pictures of the screen on a Mac, without Freefall's own windows in them.

macOS takes the picture and makes it small on the graphics card, so a 5K display costs no more than a small one. Every
display is asked for at the same time; "all displays" puts the pictures together, each where it stands on the desk.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import Any

from freefall.capture.backends import CaptureError
from freefall.capture.displays import list_displays
from freefall.types import DisplayGeometry
from PIL import Image

ANSWER_LIMIT_S = 5.0
LAYOUT_AGE_S = 3.0  # which displays and windows there are is looked up again after this
SDR = 0  # SCCaptureDynamicRangeSDR
BGRA = 0x42475241
Box = tuple[int, int, int, int]  # left, top, width, height


def fit(width: float, height: float, max_edge: int) -> float:
    """How much smaller a picture has to be to fit. Never larger than it is."""
    return min(1.0, max_edge / max(width, height))


def placed(whole: DisplayGeometry, displays: list[DisplayGeometry], max_edge: int) -> tuple[tuple[int, int], list[Box]]:
    """The size of the picture of `whole`, and where each display goes in it."""
    sharpest = max((d.scale for d in displays), default=1.0)
    scale = fit(whole.width_pt * sharpest, whole.height_pt * sharpest, max_edge) * sharpest
    size = max(1, round(whole.width_pt * scale)), max(1, round(whole.height_pt * scale))
    boxes = []
    for display in displays:
        left, top = round((display.x - whole.x) * scale), round((display.y - whole.y) * scale)
        right = round((display.x - whole.x + display.width_pt) * scale)
        bottom = round((display.y - whole.y + display.height_pt) * scale)
        boxes.append((left, top, max(1, right - left), max(1, bottom - top)))
    return size, boxes


class _Answer:
    """Waits for macOS to call back with (result, error)."""

    def __init__(self, ask: Callable[[Callable[[Any, Any], None]], None]) -> None:
        self._done, self._result, self._error = threading.Event(), None, None
        ask(self._take)

    def _take(self, result: Any, error: Any) -> None:
        self._result, self._error = result, error
        self._done.set()

    def get(self, what: str) -> Any:
        if not self._done.wait(ANSWER_LIMIT_S):
            raise CaptureError(f"macOS did not answer in time ({what})")
        if self._result is None:
            raise CaptureError(f"{what}: {self._error}")
        return self._result


def to_picture(image: Any) -> Image.Image:
    import Quartz

    size = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
    pixels = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(image))
    row = Quartz.CGImageGetBytesPerRow(image)
    return Image.frombytes("RGB", size, bytes(pixels), "raw", "BGRX", row)


class ScreenKit:
    """The calls to macOS. The pictures of several displays are taken side by side."""

    def __init__(self) -> None:
        import ScreenCaptureKit

        self._kit = ScreenCaptureKit
        self._displays: dict[int, Any] = {}
        self._ours: list[Any] = []
        self._looked_at = 0.0

    def _look(self, wanted: list[int]) -> None:
        now = time.monotonic()
        if now - self._looked_at < LAYOUT_AGE_S and all(number in self._displays for number in wanted):
            return
        content = self._kit.SCShareableContent
        ask = content.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_
        found = _Answer(lambda done: ask(False, True, done)).get("macOS did not let the screen be read")
        self._displays = {int(display.displayID()): display for display in found.displays()}
        self._ours = [app for app in found.applications() if app.processID() == os.getpid()]
        self._looked_at = now

    def _start(self, number: int, size: tuple[int, int]) -> _Answer:
        display = self._displays.get(number)
        if display is None:
            raise CaptureError("a display is gone")
        only = self._kit.SCContentFilter.alloc()
        only = only.initWithDisplay_excludingApplications_exceptingWindows_(display, self._ours, [])
        how = self._kit.SCStreamConfiguration.alloc().init()
        how.setWidth_(size[0])
        how.setHeight_(size[1])
        how.setScalesToFit_(True)
        how.setPixelFormat_(BGRA)
        how.setShowsCursor_(False)  # it is the user's, not Freefall's
        take = self._kit.SCScreenshotManager.captureImageWithFilter_configuration_completionHandler_
        return _Answer(lambda done: take(only, how, done))

    def take(self, wanted: list[tuple[int, tuple[int, int]]]) -> list[Image.Image]:
        """One picture of each (display, size)."""
        self._look([number for number, _size in wanted])
        try:
            answers = [self._start(number, size) for number, size in wanted]
            return [to_picture(answer.get("macOS did not let the screen be read")) for answer in answers]
        except CaptureError:
            self._looked_at = 0.0  # displays may have come or gone
            raise


class MacBackend:
    """Upstream's interface for taking pictures."""

    name = "screencapturekit"

    def __init__(
        self, kit: Any = None, displays: Callable[[], list[DisplayGeometry]] = list_displays, whole_id: int = 0
    ) -> None:
        self._kit, self._list, self._whole_id = kit or ScreenKit(), displays, whole_id

    def grab(self, display: DisplayGeometry, max_edge: int) -> Image.Image:
        shown = self._list() if display.display_id == self._whole_id else [display]
        if not shown:
            raise CaptureError("no display is on")
        size, boxes = placed(display, shown, max_edge)
        pictures = self._kit.take([(d.display_id, box[2:]) for d, box in zip(shown, boxes, strict=True)])
        if len(pictures) == 1 and pictures[0].size == size:
            return pictures[0]
        whole = Image.new("RGB", size)  # black where there is no display
        for picture, box in zip(pictures, boxes, strict=True):
            whole.paste(picture, box[:2])
        return whole
