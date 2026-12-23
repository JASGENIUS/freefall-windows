"""Pictures of the desktop, taken in strips. A stand-in plays the screen: nothing real is copied."""

import pytest
from freefall.capture.backends import CaptureError
from freefall.types import DisplayGeometry

from freefall_win import desktop_picture, session
from freefall_win.desktop_picture import REST_S, STRIP_PIXELS, StripBackend, strips


class DrawnScreen:
    """Every row has a colour of its own, so a strip in the wrong place shows."""

    made: list["DrawnScreen"] = []  # noqa: RUF012

    def __init__(self, x, y, width, height, fails_at=None):
        self.where, self.width, self.fails_at, self.closed = (x, y, width, height), width, fails_at, False
        self.memory = bytearray(width * height * 4)
        DrawnScreen.made.append(self)

    def copy(self, top, rows):
        if self.fails_at is not None and top >= self.fails_at:
            raise CaptureError("locked")
        for row in range(top, top + rows):
            at = row * self.width * 4
            self.memory[at : at + self.width * 4] = bytes((row % 256, row // 256, 7, 0)) * self.width

    def pixels(self):
        return bytes(self.memory)

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def nothing_made():
    DrawnScreen.made = []


@pytest.mark.parametrize("size", [(3840, 1216), (1920, 1080), (7680, 4320), (1, 1), (3, 2_000_000)])
def test_the_strips_cover_every_row_once_and_none_is_big(size):
    width, height = size
    found = list(strips(width, height))

    assert [top for top, _ in found] == [sum(rows for _, rows in found[:n]) for n in range(len(found))]
    assert sum(rows for _, rows in found) == height and all(rows * width <= STRIP_PIXELS for _, rows in found)


def test_a_picture_is_put_together_from_the_strips_with_a_rest_between_them():
    rests = []

    picture = StripBackend(DrawnScreen, rests.append).grab(DisplayGeometry(1, -1920, 0, 1920, 1000, 1.0), 4000)

    screen = DrawnScreen.made[0]
    assert picture.size == (1920, 1000) and screen.where == (-1920, 0, 1920, 1000) and screen.closed
    assert [picture.getpixel((5, row)) for row in (0, 207, 208, 999)] == [
        (7, row // 256, row % 256) for row in (0, 207, 208, 999)
    ]
    assert rests == [REST_S] * (len(list(strips(1920, 1000))) - 1)


def test_a_picture_is_made_as_small_as_asked():
    picture = StripBackend(DrawnScreen, lambda _s: None).grab(DisplayGeometry(1, 0, 0, 1920, 1080, 1.0), 960)

    assert picture.size == (960, 540)


def test_a_screen_that_locks_halfway_is_an_error_and_leaves_nothing_open():
    backend = StripBackend(lambda *at: DrawnScreen(*at, fails_at=400), lambda _s: None)

    with pytest.raises(CaptureError):
        backend.grab(DisplayGeometry(1, 0, 0, 1920, 1080, 1.0), 960)

    assert DrawnScreen.made[0].closed


def test_the_session_takes_its_pictures_this_way():
    assert session.make_backend is desktop_picture.make_backend
