"""The hooks for the user's mouse and keyboard are in while a request runs, and at no other time."""

import sys

import pytest
from fakes import FakeMonitor

from freefall_win.user_watch import UserWatch


@pytest.fixture
def made(monkeypatch):
    monkeypatch.setattr(FakeMonitor, "made", [])
    monkeypatch.setattr(FakeMonitor, "start_error", None)
    return FakeMonitor.made


def watch(make=FakeMonitor) -> UserWatch:
    return UserWatch(make, "switch", lambda *_event: None, lambda: None)


def test_each_time_there_is_one_new_watcher_and_the_old_one_is_gone(made):
    user = watch()

    said = user.start(), user.start()
    first = user.on
    user.stop()
    between = user.on
    user.start()

    assert said == ("", "") and (first, between, user.on) == (True, False, True)
    assert [monitor.running for monitor in made] == [False, True]


def test_a_new_kill_switch_reaches_the_watcher_that_runs_and_the_next_one(made):
    user = watch()
    user.start()

    user.use("fresh")
    running = made[-1].killswitch
    user.stop()
    user.start()

    assert running == "fresh" and made[-1].killswitch == "fresh"


def test_one_that_cannot_start_says_why_and_leaves_nothing_behind(made, monkeypatch):
    monkeypatch.setattr(FakeMonitor, "start_error", "no hooks today")
    user = watch()

    failed = user.start(), user.on
    monkeypatch.setattr(FakeMonitor, "start_error", None)

    assert failed == ("no hooks today", False) and user.start() == "" and user.on


def test_one_that_broke_while_it_ran_is_replaced(made):
    user = watch()
    user.start()
    made[-1].error = "the hook thread ended"

    broken = user.on
    user.start()

    assert not broken and user.on and len(made) == 2 and not made[0].running


@pytest.mark.skipif(sys.platform != "win32", reason="the hooks of Windows")
def test_the_real_monitor_can_be_had_again_after_it_was_stopped(monkeypatch):
    """With the hooks themselves replaced: no test listens to this PC's mouse and keyboard."""
    from freefall.act import interrupt, interrupt_win

    monkeypatch.setattr(interrupt_win, "run_hook", lambda monitor: monitor._ready.set())
    monkeypatch.setattr(interrupt_win, "stop_hook", lambda _monitor: None)
    user = watch(interrupt.UserInputMonitor)

    assert [user.start(), user.stop(), user.start()] == ["", None, ""]
