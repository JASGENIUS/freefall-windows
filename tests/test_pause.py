"""Using the computer while Freefall works pauses it; leaving it alone lets it carry on."""

import asyncio
import time

import pytest
from fakes import TOKEN, Brain, FakeCapturer, FakeExecutor, FakeMonitor, brain_says, install
from websockets.asyncio.server import serve

from freefall_win import events, protocol
from freefall_win import pause as pause_module
from freefall_win import session as session_module
from freefall_win.pause import CUT_SHORT, NOT_RUN, Pause
from freefall_win.session import Session, SessionConfig


@pytest.fixture(autouse=True)
def quick_and_no_real_input(monkeypatch):
    install(monkeypatch)
    monkeypatch.setattr(pause_module, "RESUME_AFTER_S", 0.15)
    monkeypatch.setattr(pause_module, "RECENT_S", 0.1)
    monkeypatch.setattr(pause_module, "POLL_S", 0.01)
    monkeypatch.setattr(pause_module, "PLANNING_TAKES_S", 0.1)


def run(script, *, resumes=True, mode=protocol.MODE_DRIVE) -> tuple[Brain, list]:
    brain, seen, made = Brain(script), [], {}
    brain.session_events = lambda: [event.kind for event in seen]

    async def main() -> None:
        async with serve(brain.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            cfg = SessionConfig(f"ws://127.0.0.1:{port}", TOKEN, mode, True, 1, resumes=resumes)
            made["session"] = brain.session = Session(cfg, seen.append)
            await asyncio.wait_for(made["session"].run(), 10)

    asyncio.run(main())
    brain.check()
    return brain, seen


def lines(frame, *names, line="click 1 1") -> list[dict]:
    return [{"cmd_id": name, "line": line, "seq": frame.seq, "mode": "drive"} for name in names]


def results(brain) -> dict:
    return {r["cmd_id"]: r.get("error") for e in brain.of("computer.command.results") for r in e.data["results"]}


def of(seen, kind) -> list:
    return [event for event in seen if event.kind == kind]


def user(kind="key_down") -> None:
    FakeMonitor.made[0].on_user_input(kind, None, time.monotonic())


async def look_and_think(ws) -> None:
    """The last list of lines is over, and the planner takes its time over the next one."""
    await ws.send(brain_says("computer.label.updated", label="Listening"))
    await asyncio.sleep(0.15)


def test_a_click_of_yours_pauses_the_work_and_it_carries_on_after_a_fresh_look():
    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = lambda: user("mouse_down")
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a", "b")))
        await brain.wait_for("computer.command.results", count=2)
        executor.during = None
        await ws.send(brain_says("computer.label.updated", label="Listening"))  # that list is over
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "b2")))  # written together with the first
        await brain.wait_for("computer.command.results", count=3)
        await look_and_think(ws)
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "c")))
        await brain.wait_for("computer.command.results", count=4)

    brain, seen = run(script)

    assert results(brain) == {"a": CUT_SHORT, "b": NOT_RUN, "b2": NOT_RUN, "c": None}
    assert len(FakeExecutor.made[0].ran) == 2  # "b" and "b2" were planned before the user changed things
    assert len(of(seen, events.PAUSED)) == 1 and len(of(seen, events.RESUMED)) == 1
    assert of(seen, events.STOPPED) == [] and brain.of("computer.input.nack") == []
    assert FakeExecutor.made[0].releases >= 1 and not FakeExecutor.made[0].killswitch.stopped


def test_it_waits_for_as_long_as_you_keep_typing():
    waited = []

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        began = time.monotonic()
        for _ in range(8):
            await asyncio.sleep(0.05)
            user()
        await brain.wait_for("computer.command.results")
        waited.append(time.monotonic() - began)

    brain, _seen = run(script)

    assert waited[0] >= 0.5 and results(brain) == {"a": CUT_SHORT}


def test_a_line_that_comes_due_while_you_are_typing_waits_and_does_not_run():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        user()
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")

    brain, seen = run(script)

    assert FakeExecutor.made[0].ran == [] and results(brain) == {"a": NOT_RUN}
    assert len(of(seen, events.PAUSED)) == 1


def test_moving_the_mouse_or_scrolling_does_not_pause():
    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = lambda: (user("mouse_move"), user("scroll"))
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")

    brain, seen = run(script)

    assert results(brain) == {"a": None} and of(seen, events.PAUSED) == []


def test_the_brain_hears_back_before_it_gives_up_on_a_line(monkeypatch):
    monkeypatch.setattr(pause_module, "HOLD_S", 0.1)
    monkeypatch.setattr(pause_module, "RESUME_AFTER_S", 0.4)

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")
        executor.during = None
        user()
        await ws.send(brain_says("computer.label.updated", label="Listening"))
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "b")))  # still in use: held as well
        await brain.wait_for("computer.command.results", count=2)

    brain, seen = run(script)

    assert results(brain) == {"a": CUT_SHORT, "b": NOT_RUN} and len(FakeExecutor.made[0].ran) == 1
    assert len(of(seen, events.PAUSED)) == 1  # one long pause, said once


def test_using_the_computer_for_minutes_ends_the_task(monkeypatch):
    monkeypatch.setattr(pause_module, "PAUSE_MAX_S", 0.2)

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        for _ in range(8):
            await asyncio.sleep(0.05)
            user()
        await brain.wait_for("computer.input.nack")

    brain, seen = run(script)

    assert [e.text for e in of(seen, events.STOPPED)] == ["Stopped: you took over."]
    assert brain.of("computer.input.nack")[0].data["scope"] == "user-input"


def test_escape_twice_stops_a_paused_task_at_once():
    async def script(brain, ws):
        frame, monitor, executor = FakeCapturer.made[0].emit(), FakeMonitor.made[0], FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await asyncio.sleep(0.05)
        monitor.on_kill()
        await brain.wait_for("computer.command.results")

    brain, seen = run(script)

    assert results(brain) == {"a": "stopped"} and of(seen, events.RESUMED) == []
    assert [e.text for e in of(seen, events.STOPPED)] == ["Stopped: Esc twice."]


def test_the_enter_that_sent_a_request_does_not_pause_it():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        user()
        await brain.session.prepare()
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")

    brain, seen = run(script)

    assert results(brain) == {"a": None} and of(seen, events.PAUSED) == []


def test_a_request_that_ended_while_paused_leaves_the_next_one_working(monkeypatch):
    monkeypatch.setattr(pause_module, "HOLD_S", 0.05)

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")
        executor.during = None
        await brain.session.prepare()
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "next")))
        await brain.wait_for("computer.command.results", count=2)

    brain, _seen = run(script)

    assert results(brain) == {"a": CUT_SHORT, "next": None}
    assert not FakeExecutor.made[0].killswitch.stopped


def test_letting_go_of_a_key_still_runs_after_a_pause():
    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")
        executor.during = None
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "let-go", line="release mouse")))
        await brain.wait_for("computer.command.results", count=2)

    brain, _seen = run(script)

    assert results(brain) == {"a": CUT_SHORT, "let-go": None}


def test_a_planner_that_cannot_carry_on_is_stopped_as_before():
    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.input.nack")

    _brain, seen = run(script, resumes=False)

    assert [e.text for e in of(seen, events.STOPPED)] == ["Stopped: you took over."] and of(seen, events.PAUSED) == []


def test_the_hold_is_shorter_than_the_brain_waits_for_a_line():
    assert Pause().quiet() and session_module.BRAIN_WAITS_S == 30
    import importlib

    fresh = importlib.reload(pause_module)
    assert fresh.HOLD_S + fresh.RESUME_AFTER_S < session_module.BRAIN_WAITS_S


# ------------------------------------------------------------------ found in review
def test_clicking_allow_is_an_answer_and_not_the_user_stepping_in(monkeypatch):
    monkeypatch.setattr(session_module.win32, "meant_for_us", lambda kind: kind == "mouse_down")

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await brain.session.prepare()
        user("mouse_down")  # on the Allow button
        await brain.session.confirm("q1", True)
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "approved")))
        await brain.wait_for("computer.command.results")

    brain, seen = run(script)

    assert results(brain) == {"approved": None} and brain.of("confirm.reply")
    assert of(seen, events.PAUSED) == []


def test_after_a_pause_longer_than_the_hold_the_next_line_runs(monkeypatch):
    monkeypatch.setattr(pause_module, "HOLD_S", 0.1)

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = user
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await asyncio.sleep(0.1)
        user()  # still typing when the held line is answered
        await brain.wait_for("computer.command.results")
        await ws.send(brain_says("computer.label.updated", label="Listening"))
        executor.during = None
        await asyncio.sleep(0.4)  # the user is done, and the planner looks and thinks
        seen_meanwhile.extend(brain.session_events())
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "b")))
        await brain.wait_for("computer.command.results", count=2)

    seen_meanwhile = []
    brain, _seen = run(script)

    assert results(brain) == {"a": CUT_SHORT, "b": None}
    assert events.RESUMED in seen_meanwhile  # the card does not wait for the next line to say so


def test_a_line_cut_short_near_its_end_is_answered_before_the_brain_gives_up(monkeypatch):
    monkeypatch.setattr(pause_module, "HOLD_S", 0.5)
    took = []

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]

        async def long_line():
            await asyncio.sleep(0.4)
            user()

        async def typing_on():
            await asyncio.sleep(0.45)
            for _ in range(12):
                user()
                await asyncio.sleep(0.05)

        executor.during = long_line
        began = time.monotonic()
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        user_types = asyncio.create_task(typing_on())
        await brain.wait_for("computer.command.results")
        took.append(time.monotonic() - began)
        await user_types

    run(script)

    assert took[0] < 0.8  # counted from when the line came in, not from the click


def test_typing_while_the_planner_thinks_pauses_and_its_next_steps_do_not_run():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await brain.session.prepare()
        user()  # into a window of the user's, which is now in front
        await asyncio.sleep(0.3)  # they stop, and the planner is still thinking about the picture from before
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")
        await look_and_think(ws)
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "b")))
        await brain.wait_for("computer.command.results", count=2)

    brain, seen = run(script)

    assert results(brain) == {"a": NOT_RUN, "b": None}
    assert len(of(seen, events.PAUSED)) == 1 and len(of(seen, events.RESUMED)) == 1


def test_typing_with_no_request_running_pauses_nothing():
    async def script(brain, _ws):
        FakeCapturer.made[0].emit()
        await brain.session.prepare()
        await brain.session.return_pointer()
        user()
        await asyncio.sleep(0.05)

    _brain, seen = run(script)

    assert of(seen, events.PAUSED) == []


def test_a_button_the_user_still_holds_keeps_it_paused(monkeypatch):
    holding = [True]
    monkeypatch.setattr(session_module.win32, "holds_input", lambda: holding[0])

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.during = lambda: user("mouse_down")  # the start of a long drag
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await asyncio.sleep(0.4)
        assert results(brain) == {}
        holding[0] = False
        await brain.wait_for("computer.command.results")

    brain, _seen = run(script)

    assert results(brain) == {"a": CUT_SHORT}


def test_in_watch_mode_the_user_can_work_on_without_pausing_anything():
    async def script(brain, _ws):
        await brain.session.prepare()
        user()
        await asyncio.sleep(0.05)

    _brain, seen = run(script, mode=protocol.MODE_DRY_RUN)

    assert of(seen, events.PAUSED) == [] and of(seen, events.STOPPED) == []


def test_with_a_planner_that_cannot_look_again_a_click_while_it_thinks_ends_the_task_once():
    async def script(brain, _ws):
        await brain.session.prepare()
        user("mouse_down")
        user("mouse_down")
        await brain.wait_for("computer.input.nack")

    brain, seen = run(script, resumes=False)

    assert [e.text for e in of(seen, events.STOPPED)] == [session_module.TOOK_OVER]
    assert len(brain.of("computer.input.nack")) == 1 and of(seen, events.PAUSED) == []


def test_a_stop_while_it_is_paused_between_steps_is_for_good():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await brain.session.prepare()
        user()
        await asyncio.sleep(0.03)
        await brain.session.stop_task()
        await asyncio.sleep(0.3)  # long past the moment it would have carried on
        await ws.send(brain_says("computer.commands", cmds=lines(frame, "a")))
        await brain.wait_for("computer.command.results")

    brain, seen = run(script)

    assert results(brain) == {"a": "stopped"} and FakeExecutor.made[0].ran == []
    assert len(of(seen, events.PAUSED)) == 1 and of(seen, events.RESUMED) == []
