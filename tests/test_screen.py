"""Pictures of the screen: none while idle, a sharp eye while the planner looks, waits that end when they can."""

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.types import DisplayGeometry
from PIL import Image, ImageDraw

from freefall_win import screen
from freefall_win.screen import ScreenWatch, wait_for_screen

DESK = DisplayGeometry(0, 0, 0, 3840, 1216, 1.0)
SIZE = (2560, 811)


def desk(*boxes) -> Image.Image:
    image = Image.new("RGB", SIZE, (118, 150, 86))
    for box in boxes:
        ImageDraw.Draw(image).rectangle(box, fill=(238, 238, 210))
    return image


PIECE = (300, 300, 366, 366)  # one square of a chess board, as large as it is in a picture of two monitors
CARET = (900, 400, 901, 410)


class FakeScreen:
    name = "fake"

    def __init__(self):
        self.image, self.grabs, self.fail = desk(), 0, None

    def grab(self, _display, _max_edge):
        self.grabs += 1
        if self.fail:
            raise OSError(self.fail)
        return self.image


@pytest.fixture
def watch():
    made = []

    def start(**options):
        fake, frames = FakeScreen(), []
        options = {"fps": 50.0, "heartbeat_s": 60.0} | options
        watcher = ScreenWatch(fake, DESK, SessionClock(), FrameRing(32), on_frame=frames.append, **options).start()
        made.append(watcher)
        assert until(lambda: frames)
        return SimpleNamespace(watcher=watcher, screen=fake, frames=frames)

    yield start
    for watcher in made:
        watcher.stop()


def until(condition, seconds=3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.005)
    return False


def test_one_picture_at_the_start_and_then_none_until_a_request(watch):
    w = watch()
    time.sleep(0.15)
    at_rest = w.screen.grabs
    w.watcher.resume()

    assert at_rest <= 2 and until(lambda: w.screen.grabs > at_rest + 3)
    w.watcher.rest()
    time.sleep(0.05)
    after = w.screen.grabs
    time.sleep(0.15)
    assert w.screen.grabs == after


def test_a_new_request_gets_a_new_picture_even_when_nothing_changed(watch):
    w = watch()
    time.sleep(0.03)  # Python 3.12's clock on Windows moves in steps of 16 ms

    w.watcher.resume()

    assert until(lambda: len(w.frames) == 2) and w.frames[1].t > w.frames[0].t


def test_a_small_change_is_seen_while_the_planner_looks(watch):
    w = watch()
    w.watcher.resume()
    assert until(lambda: len(w.frames) == 2)
    w.watcher.look()
    assert until(lambda: len(w.frames) == 3)

    w.screen.image = desk(PIECE)

    assert until(lambda: len(w.frames) == 4, 0.5)


def test_a_small_change_does_not_send_a_picture_while_steps_run(watch):
    w = watch()
    w.watcher.resume()
    assert until(lambda: len(w.frames) == 2)

    w.screen.image = desk(PIECE)  # the brain would refuse a step whose target looks different
    time.sleep(0.2)

    assert len(w.frames) == 2 and w.watcher.changed_at is not None


def test_a_blinking_caret_is_not_a_change(watch):
    w = watch()
    w.watcher.resume()
    w.watcher.look()
    assert until(lambda: len(w.frames) >= 2)
    time.sleep(0.05)
    sent = len(w.frames)

    w.screen.image = desk(CARET)
    time.sleep(0.2)

    assert len(w.frames) == sent and w.watcher.changed_at is None


def test_a_screen_that_cannot_be_captured_is_reported_once_and_ends(watch):
    lost = threading.Event()
    w = watch(on_capture_lost=lost.set)
    w.screen.fail = "BitBlt: Access is denied."

    w.watcher.resume()

    assert lost.wait(3) and "Access is denied" in w.watcher.last_error


def test_stopping_does_not_wait_for_a_request(watch):
    w = watch()
    began = time.monotonic()

    w.watcher.stop()

    assert time.monotonic() - began < 0.5


# ------------------------------------------------------------------ waits
def timed(ms, changes=(), *, stopped=lambda: False) -> tuple[bool, float]:
    """Wait `ms` while the screen changes at those seconds. Returns (ran to its end or settled, seconds)."""
    clock = SimpleNamespace(now=time.monotonic)
    seen = SimpleNamespace(changed_at=None)

    async def main():
        loop = asyncio.get_running_loop()
        for at in changes:
            loop.call_later(at, lambda: setattr(seen, "changed_at", clock.now()))
        began = time.monotonic()
        done = await wait_for_screen(ms, seen, clock, stopped)
        return done, time.monotonic() - began

    return asyncio.run(main())


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(screen, "OWN_EFFECT_S", 0.1)
    monkeypatch.setattr(screen, "STILL_S", 0.1)
    monkeypatch.setattr(screen, "WAIT_POLL_S", 0.01)


def test_a_long_wait_ends_soon_after_the_screen_has_changed_and_come_to_rest(quick):
    done, seconds = timed(3000, [0.3, 0.35, 0.4])

    assert done and 0.48 <= seconds < 0.8


def test_what_the_step_itself_changed_does_not_end_the_wait(quick):
    assert timed(1000, [0.02, 0.08])[1] >= 0.99


def test_a_wait_lasts_its_full_time_when_nothing_happens_or_nothing_settles(quick):
    assert timed(1000)[1] >= 0.99
    assert timed(1000, [n / 20 for n in range(3, 20)])[1] >= 0.95


def test_a_stop_ends_a_wait_at_once(quick):
    began = time.monotonic()

    done, seconds = timed(3000, stopped=lambda: time.monotonic() - began > 0.1)

    assert not done and seconds < 0.5


def test_a_stop_that_arrives_just_as_it_starts_waiting_is_not_lost(watch):
    w = watch()

    class ClearedRightAfterTheStop(threading.Event):
        def clear(self):
            w.watcher._stop.set()
            self.set()
            super().clear()  # the wake-up of the stop is gone

    w.watcher._wake, woken = ClearedRightAfterTheStop(), w.watcher._wake
    woken.set()

    assert until(lambda: not w.watcher._thread.is_alive())
