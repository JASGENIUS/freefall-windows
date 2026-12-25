import asyncio
import time

import pytest
from fakes import (
    DISPLAY,
    SIDE_DISPLAY,
    TOKEN,
    Brain,
    BrainThread,
    FakeCapturer,
    FakeExecutor,
    FakeMonitor,
    FakeMouse,
    brain_says,
    install,
)
from freefall.types import Frame
from websockets.asyncio.server import serve

from freefall_win import events, protocol
from freefall_win import session as session_module
from freefall_win.session import NOT_OUR_BRAIN, Session, SessionConfig
from freefall_win.session_runner import SessionRunner

HELD: dict = {}  # the session under test, for scripts that act as the user


def run(brain: Brain, *, mode=protocol.MODE_DRY_RUN, token=TOKEN, display=1, sink=None) -> list:
    """Run one session against `brain` until it ends; return the interface events."""
    seen = [] if sink is None else sink

    async def main() -> None:
        async with serve(brain.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            cfg = SessionConfig(f"ws://127.0.0.1:{port}", token, mode, mode == protocol.MODE_DRIVE, display)
            HELD["session"] = Session(cfg, seen.append)
            await asyncio.wait_for(HELD["session"].run(), 10)

    asyncio.run(main())
    brain.check()
    return seen


def kinds(seen) -> list[str]:
    return [event.kind for event in seen]


def of(seen, kind):
    return [event for event in seen if event.kind == kind]


@pytest.fixture(autouse=True)
def no_real_screen_or_input(monkeypatch):
    install(monkeypatch)


def test_a_session_sends_frames_and_reports_a_planned_command_in_watch_mode():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await brain.wait_for("media.frame.meta")
        await ws.send(brain_says("computer.label.updated", label="Working"))
        await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": "c1", "line": "click 10 10", "seq": frame.seq}]))
        await brain.wait_for("computer.command.results")
        await ws.send(brain_says("say", text="Here is the plan."))

    brain = Brain(script)

    seen = run(brain)

    assert kinds(seen) == [events.CONNECTED, events.LABEL, events.POINTER, events.COMMAND, events.SAY, events.CLOSED]
    assert of(seen, events.POINTER)[0].data == {"x": 15.8, "y": 15.8}  # where "click 10 10" lands on the desktop
    assert seen[0].text == "fake:demo" and of(seen, events.COMMAND)[0].data["dry_run"] is True
    (result,) = brain.of("computer.command.results")[0].data["results"]
    assert result["cmd_id"] == "c1" and result["ok"] is True and result["observed"] == {"via": "dry-run"}
    assert protocol.MEDIA_HEADER.unpack_from(brain.media[0])[0] == protocol.MEDIA_SCREEN_FRAME
    assert brain.media[0].endswith(b"jpeg-bytes")
    meta = brain.of("media.frame.meta")[0].data
    assert (meta["seq"], meta["width"], meta["height"], meta["display"]) == (1, 1280, 720, 1)
    assert FakeExecutor.made[0].ran == [] and brain.create["modes"] == ["dry-run"]
    assert FakeCapturer.made[0].stopped and not FakeMonitor.made[0].running


def test_nothing_is_sent_to_a_program_that_cannot_prove_it_is_our_brain():
    brain = Brain(token="x" * 64)

    seen = run(brain)

    assert kinds(seen) == [events.CLOSED] and seen[0].text == NOT_OUR_BRAIN
    assert brain.media == [] and brain.received == [] and FakeCapturer.made == []


def test_a_port_with_no_brain_ends_the_session_with_a_reason():
    seen = []
    cfg = SessionConfig("ws://127.0.0.1:9", TOKEN, display=1)

    asyncio.run(asyncio.wait_for(Session(cfg, seen.append).run(), 10))

    assert kinds(seen) == [events.CLOSED] and seen[0].text


def test_a_session_begins_once_the_screen_is_awake(monkeypatch):
    """Seen on a Mac that was asleep when Freefall opened: it stayed disconnected until somebody chose Restart."""
    looks = iter([[], [], []])
    monkeypatch.setattr(session_module, "SCREEN_LOOK_S", 0.01)
    monkeypatch.setattr(session_module, "list_displays", lambda: next(looks, [DISPLAY]))

    seen = run(Brain())

    assert kinds(seen)[:2] == [events.ERROR, events.CONNECTED]
    assert "asleep or locked" in seen[0].text and seen[0].data["code"] == "capture"


def test_a_session_that_waits_for_the_screen_can_be_closed(monkeypatch):
    monkeypatch.setattr(session_module, "SCREEN_LOOK_S", 60.0)
    monkeypatch.setattr(session_module, "list_displays", list)
    seen = []
    runner = SessionRunner(SessionConfig("ws://127.0.0.1:9", TOKEN, display=1), seen.append).start()
    assert wait_until(lambda: events.ERROR in kinds(seen))

    runner.close()

    assert kinds(seen) == [events.ERROR, events.CLOSED] and not runner._thread.is_alive()


def test_act_mode_posts_each_line_and_reports_what_could_not_run():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        cmds = [
            {"cmd_id": "ok", "line": "click 10 10", "seq": frame.seq, "mode": "drive"},
            {"cmd_id": "old", "line": "click 10 10", "seq": 99, "mode": "drive"},
            {"cmd_id": "bad", "line": "frobnicate now", "seq": frame.seq, "mode": "drive"},
            {"cmd_id": "plan", "line": "click 10 10", "seq": frame.seq, "mode": "dry-run"},
        ]
        await ws.send(brain_says("computer.commands", cmds=cmds))
        await brain.wait_for("computer.command.results", count=4)

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    results = {r["cmd_id"]: r for e in brain.of("computer.command.results") for r in e.data["results"]}
    assert results["ok"]["ok"] is True and results["ok"]["observed"] == {"via": "hid-events"}
    assert results["old"]["error"] == "no_frame_mapping" and results["bad"]["error"] == "bad_command"
    assert results["plan"]["observed"] == {"via": "dry-run"} and results["plan"]["ok"] is True
    assert len(FakeExecutor.made[0].ran) == 1 and FakeExecutor.made[0].live is True
    assert brain.create["drive_consent"] is True and "drive" in brain.create["modes"]
    assert [e.data["error"] for e in of(seen, events.COMMAND)] == [None, "no_frame_mapping", "bad_command", None]


def test_an_executor_error_is_reported_to_the_brain():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        FakeExecutor.made[0].error = "stale_target"
        await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": "c1", "line": "click 1 1", "seq": frame.seq}]))
        await brain.wait_for("computer.command.results")

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    (result,) = brain.of("computer.command.results")[0].data["results"]
    assert result["ok"] is False and result["error"] == "stale_target"


def test_escape_twice_stops_tells_the_brain_and_is_ready_for_the_next_request():
    switches = []

    async def script(brain, ws):
        executor = FakeExecutor.made[0]
        await HELD["session"].prepare()
        switches.append(FakeMonitor.made[-1].killswitch)
        FakeMonitor.made[-1].on_kill()
        await brain.wait_for("computer.input.nack")
        await asyncio.sleep(0.05)
        switches.append(executor.killswitch)  # still the stopped one: the brain has not answered yet
        await ws.send(brain_says("computer.label.updated", label="Paused"))
        await asyncio.sleep(0.05)
        switches.append(executor.killswitch)

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert of(seen, events.STOPPED)[0].text == "Stopped: Esc twice."
    assert brain.of("computer.input.nack")[0].data["scope"] == "escape"
    assert switches[0].stopped and switches[1] is switches[0]
    assert not switches[2].stopped and FakeExecutor.made[0].killswitch is switches[2]


def test_your_own_click_while_freefall_acts_stops_it_but_not_while_it_is_idle():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        monitor, executor = FakeMonitor.made[0], FakeExecutor.made[0]
        monitor.on_user_input("mouse_down", None, 0.0)  # idle: not a takeover
        monitor.on_user_input("mouse_move", None, 0.0)
        executor.during = lambda: monitor.on_user_input("mouse_down", None, 0.0)
        cmds = [{"cmd_id": f"c{n}", "line": "click 1 1", "seq": frame.seq} for n in range(3)]
        await ws.send(brain_says("computer.commands", cmds=cmds))
        await brain.wait_for("computer.input.nack")
        await asyncio.sleep(0.05)

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert [e.text for e in of(seen, events.STOPPED)] == ["Stopped: you took over."]
    assert brain.of("computer.input.nack")[0].data["scope"] == "user-input"
    assert len(FakeExecutor.made[0].ran) == 1  # the lines still waiting were dropped


def click(cmd_id: str, frame) -> dict:
    return {"cmd_id": cmd_id, "line": "click 1 1", "seq": frame.seq}


def results(brain) -> dict:
    return {r["cmd_id"]: r for e in brain.of("computer.command.results") for r in e.data["results"]}


def test_after_a_stop_lines_are_refused_until_the_brain_has_taken_the_stop_in():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        FakeMonitor.made[0].on_kill()
        await brain.wait_for("computer.input.nack")
        await ws.send(brain_says("computer.commands", cmds=[click("sent-before-the-brain-knew", frame)]))
        await brain.wait_for("computer.command.results")
        await ws.send(brain_says("computer.label.updated", label="Paused"))
        await ws.send(brain_says("computer.commands", cmds=[click("next-request", frame)]))
        await brain.wait_for("computer.command.results", count=2)

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["sent-before-the-brain-knew"]["error"] == "stopped"
    assert results(brain)["next-request"]["ok"] is True and len(FakeExecutor.made[0].ran) == 1


def test_a_line_still_running_when_stopped_keeps_the_stopped_switch_until_it_ends():
    seen_by_line = []

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        monitor, executor = FakeMonitor.made[0], FakeExecutor.made[0]

        async def stop_then_wait_for_the_brain():
            monitor.on_kill()
            await brain.wait_for("computer.input.nack")
            await ws.send(brain_says("computer.label.updated", label="Paused"))
            await asyncio.sleep(0.05)
            seen_by_line.append(executor.killswitch.stopped)  # what the running line reads

        executor.during = stop_then_wait_for_the_brain
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame)]))
        await brain.wait_for("computer.command.results")
        await asyncio.sleep(0.05)
        seen_by_line.append(executor.killswitch.stopped)  # after the line ended

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert seen_by_line == [True, False]


def test_a_new_request_ends_a_stop_the_brain_never_answered():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        FakeMonitor.made[0].on_kill()
        await brain.wait_for("computer.input.nack")
        await HELD["session"].submit("try again")
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame)]))
        await brain.wait_for("computer.command.results")

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["c1"]["ok"] is True and brain.of("input.text.append")[0].data == {"text": "try again"}


def test_a_line_windows_refuses_is_reported_and_the_session_carries_on():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        executor = FakeExecutor.made[0]
        executor.raises = ValueError("unavailable key on Windows: 'fn'")
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame)]))
        await brain.wait_for("computer.command.results")
        executor.raises = None
        await ws.send(brain_says("computer.commands", cmds=[click("c2", frame)]))
        await brain.wait_for("computer.command.results", count=2)

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["c1"]["error"] == "ValueError: unavailable key on Windows: 'fn'"
    assert results(brain)["c2"]["ok"] is True and seen[-1].text == "The session ended."
    assert FakeExecutor.made[0].releases >= 1


def test_act_mode_does_not_start_when_escape_twice_cannot_be_watched():
    FakeMonitor.start_error = "input monitor startup timed out"
    brain = Brain()

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert kinds(seen) == [events.CLOSED] and "Esc twice could not be set up" in seen[0].text
    assert brain.create == {} and FakeCapturer.made == []


def test_watch_mode_carries_on_without_escape_twice_and_says_so():
    FakeMonitor.start_error = "input monitor startup timed out"

    seen = run(Brain())

    assert kinds(seen) == [events.ERROR, events.CONNECTED, events.CLOSED]
    assert seen[0].data == {"code": "monitor"} and "Esc twice is not available" in seen[0].text


def test_a_resting_label_drops_lines_that_have_not_run():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        cmds = [{"cmd_id": f"c{n}", "line": "click 1 1", "seq": frame.seq} for n in range(5)]
        await ws.send(brain_says("computer.commands", cmds=cmds))
        await ws.send(brain_says("computer.label.updated", label="Idle"))
        await asyncio.sleep(0.1)

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert len(FakeExecutor.made[0].ran) <= 1 and len(of(seen, events.COMMAND)) <= 1


def test_brain_messages_become_interface_events():
    async def script(_brain, ws):
        await ws.send(brain_says("task.updated", title="Open Notepad", state="done", notes=["opened"]))
        await ws.send(brain_says("confirm.request", confirm_id="q1", summary="press return", countdown_s=30))
        await ws.send(brain_says("computer.safety.finished", outcome="block", reason="That would delete files."))
        await ws.send(brain_says("computer.safety.finished", outcome="allow"))
        await ws.send(brain_says("error", message="Model call failed", code="provider"))
        await ws.send("not json at all")
        await ws.send(b"\x00voice-out")
        await ws.send(brain_says("clock.report", offset=0.1))

    seen = run(Brain(script))

    assert kinds(seen) == [events.CONNECTED, events.TASK, events.CONFIRM, events.BLOCKED, events.ERROR, events.CLOSED]
    assert of(seen, events.TASK)[0].data == {"state": "done", "notes": ["opened"]}
    assert of(seen, events.CONFIRM)[0].data == {"confirm_id": "q1", "countdown_s": 30}
    assert of(seen, events.BLOCKED)[0].text == "That would delete files."


def test_a_new_request_follows_the_pointer_to_another_display(monkeypatch):
    install(monkeypatch, displays=(DISPLAY, SIDE_DISPLAY))
    monkeypatch.setattr(session_module, "cursor_position", lambda: (-100.0, 50.0))
    monkeypatch.setattr(session_module, "display_at", lambda _x, _y: SIDE_DISPLAY)
    session = Session(SessionConfig("ws://unused", TOKEN, display=0), lambda _event: None)
    session._display = DISPLAY
    session._start_capture()

    session.follow_cursor()
    session.follow_cursor()

    assert [c.display.display_id for c in FakeCapturer.made] == [1, 2] and FakeCapturer.made[0].stopped


def test_a_fixed_display_is_not_changed_by_the_pointer(monkeypatch):
    monkeypatch.setattr(session_module, "display_at", lambda _x, _y: SIDE_DISPLAY)
    session = Session(SessionConfig("ws://unused", TOKEN, display=1), lambda _event: None)
    session._display = DISPLAY

    session.follow_cursor()

    assert session._display is DISPLAY and FakeCapturer.made == []


def wait_until(condition, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_the_runner_takes_requests_and_answers_from_another_thread():
    async def script(brain, _ws):
        await brain.wait_for("confirm.reply")
        await brain.wait_for("computer.input.nack")

    brain, seen = Brain(script), []
    with BrainThread(brain) as server:
        runner = SessionRunner(SessionConfig(f"ws://127.0.0.1:{server.port}", TOKEN, display=1), seen.append).start()
        assert wait_until(lambda: events.CONNECTED in kinds(seen))

        runner.submit("open notepad")
        runner.confirm("q1", True)
        runner.stop_task()

        assert wait_until(lambda: events.CLOSED in kinds(seen))
        runner.close()
        runner.submit("after the session ended")  # ignored, not an error

    assert brain.of("input.text.append")[0].data == {"text": "open notepad"}
    assert brain.of("confirm.reply")[0].data == {"confirm_id": "q1", "approved": True}
    assert of(seen, events.STOPPED)[0].text == "Stopped."


# ------------------------------------------------------------------ when the user is watched
def watching() -> list[bool]:
    return [monitor.running for monitor in FakeMonitor.made if monitor.running]


def test_the_mouse_and_keyboard_are_only_watched_from_a_request_to_its_end():
    """Every movement of the mouse waits for Freefall while they are, also in a game nobody asked it to touch."""
    seen = []

    async def script(brain, ws):
        session = HELD["session"]
        await asyncio.sleep(0.05)
        seen.append(watching())
        FakeCapturer.made[0].emit()
        await session.prepare()
        seen.append(watching())
        await session.return_pointer()
        seen.append(watching())
        await ws.send(brain_says("computer.commands", cmds=[click("c1", FakeCapturer.made[0].emit())]))
        FakeExecutor.made[0].during = lambda: seen.append(watching())  # a line that comes late
        await brain.wait_for("computer.command.results")
        seen.append(watching())

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert seen == [[], [True], [], [True], []]


def test_a_step_left_from_the_last_request_does_not_end_the_watch_for_the_next_one():
    seen = []

    async def script(brain, ws):
        session, executor = HELD["session"], FakeExecutor.made[0]
        frame = FakeCapturer.made[0].emit()
        await session.prepare()
        again = []

        def during():  # the request ends while its step runs, and the next one is there already
            again.append(asyncio.ensure_future(session.return_pointer()))
            again.append(asyncio.ensure_future(session.prepare()))

        executor.during = during
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame)]))
        await brain.wait_for("computer.command.results")
        FakeCapturer.made[0].emit()
        await asyncio.gather(*again)
        await asyncio.sleep(0.05)
        seen.extend((watching(), session._requested))

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert seen == [[True], True]


def test_nothing_is_done_when_escape_twice_stops_working_between_two_requests():
    async def script(brain, _ws):
        await asyncio.sleep(0.05)
        FakeMonitor.start_error = "no hooks today"
        FakeCapturer.made[0].emit()
        await HELD["session"].submit("open notepad")
        await brain.wait_for("computer.input.nack")

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert "Esc twice could not be set up" in of(seen, events.ERROR)[0].text and events.STOPPED in kinds(seen)
    assert brain.of("input.text.append") == [] and FakeExecutor.made[0].ran == []


# ------------------------------------------------------------------ when the screen is watched
def test_the_screen_is_watched_for_a_request_and_left_alone_afterwards():
    async def script(brain, ws):
        frame, capturer = FakeCapturer.made[0].emit(), FakeCapturer.made[0]
        session = HELD["session"]
        await asyncio.sleep(0.05)
        assert capturer.asked == []  # nobody asked for anything yet
        await session.prepare()
        await ws.send(brain_says("computer.label.updated", label="Working"))
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame)]))
        await brain.wait_for("computer.command.results")
        await ws.send(brain_says("computer.label.updated", label="Listening"))
        await until(lambda: "look" in capturer.asked)
        await session.return_pointer()

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert FakeCapturer.made[0].asked == ["resume", "resume", "look", "rest"]


def test_a_request_goes_out_after_a_picture_taken_since_it_was_made(monkeypatch):
    monkeypatch.setattr(session_module, "PICTURE_WAIT_S", 3.0)
    FakeCapturer.blind = True  # the picture takes a while

    async def script(brain, _ws):
        capturer = FakeCapturer.made[0]
        capturer.taken_at = -1.0
        capturer.emit()  # an old picture
        await brain.wait_for("media.frame.meta")
        request = asyncio.create_task(HELD["session"].submit("open notepad"))
        await asyncio.sleep(0.1)
        assert brain.of("input.text.append") == []
        capturer.taken_at = HELD["session"].clock.now()
        capturer.emit()
        await request
        await brain.wait_for("input.text.append")

    brain = Brain(script)

    run(brain)

    sent = [e.type for e in brain.received if e.type in {"media.frame.meta", "input.text.append"}]
    assert sent == ["media.frame.meta", "media.frame.meta", "input.text.append"]


def test_a_stop_right_after_a_request_reaches_the_brain_after_it(monkeypatch):
    monkeypatch.setattr(session_module, "PICTURE_WAIT_S", 3.0)
    FakeCapturer.blind = True  # the picture takes a while
    took = []

    async def script(brain, _ws):
        request = asyncio.create_task(HELD["session"].submit("open notepad"))
        await asyncio.sleep(0.05)  # still waiting for its picture
        began = time.monotonic()
        await HELD["session"].stop_task()
        await brain.wait_for("computer.input.nack")
        took.append(time.monotonic() - began)
        await request

    brain = Brain(script)

    run(brain)

    sent = [e.type for e in brain.received if e.type in {"computer.input.nack", "input.text.append"}]
    assert sent == ["input.text.append", "computer.input.nack"] and took[0] < 1.0


def test_capture_that_starts_again_during_a_request_keeps_watching(monkeypatch):
    monkeypatch.setattr(session_module, "CAPTURE_RETRY_S", 0.01)

    async def script(_brain, _ws):
        FakeCapturer.made[0].emit()
        await HELD["session"].prepare()
        FakeCapturer.made[0].fail("gdi32.BitBlt() failed")
        await until(lambda: len(FakeCapturer.made) == 2)

    run(Brain(script))

    assert FakeCapturer.made[1].asked[:1] == ["resume"]


@pytest.mark.parametrize(
    ("line", "held", "early"),
    [("wait 3000", None, True), ("wait 900", None, False), ("wait 3000", "right", False), ("click 1 1", None, False)],
)
def test_only_a_long_wait_with_nothing_held_may_end_early(monkeypatch, line, held, early):
    waits = []

    async def settled(ms, _watch, _clock, stopped, _cut_short, **_step):
        waits.append(ms)
        return not stopped()

    monkeypatch.setattr(session_module, "wait_for_screen", settled)

    async def script(brain, ws):
        frame, executor = FakeCapturer.made[0].emit(), FakeExecutor.made[0]
        executor.held.keys = [held] if held else []
        cmd = {"cmd_id": "c1", "line": line, "seq": frame.seq, "mode": "drive"}
        await ws.send(brain_says("computer.commands", cmds=[cmd]))
        await brain.wait_for("computer.command.results")

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["c1"]["ok"] is True
    assert (waits, len(FakeExecutor.made[0].ran)) == (([3000], 0) if early else ([], 1))


def test_the_session_knows_which_wait_is_the_last_line_and_what_ran_before_it(monkeypatch):
    seen = []

    async def settled(_ms, _watch, _clock, _stopped, _cut_short, *, before, is_last):
        seen.append((before and before.verb, is_last()))
        return True

    monkeypatch.setattr(session_module, "wait_for_screen", settled)
    call = ["click 1 1", "wait 2000", "press return", "wait 2000"]

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()

        async def send(number, line):
            cmd = {"cmd_id": f"c{number}", "line": line, "seq": frame.seq, "mode": "drive"}
            await ws.send(brain_says("computer.commands", cmds=[cmd]))
            await brain.wait_for("computer.command.results", count=number)

        await HELD["session"].steps_announced(call)
        for number, line in enumerate(call, 1):
            await send(number, line)
        await send(5, "wait 2000")  # a call nobody announced
        await HELD["session"].steps_announced(["click 1 1"])
        await send(6, "click 1 1")
        await HELD["session"].steps_announced(["wait 2000"])  # it has looked since: the click has long shown
        await send(7, "wait 2000")

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert seen == [("click", False), ("press", True), (None, False), (None, True)]


# ------------------------------------------------------------------ capture that stops
async def until(condition, timeout: float = 5.0) -> None:
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.005)


def test_capture_that_stops_is_started_again_until_the_screen_is_back(monkeypatch):
    monkeypatch.setattr(session_module, "CAPTURE_RETRY_S", 0.01)

    async def script(brain, ws):
        FakeCapturer.made[0].emit()
        await brain.wait_for("media.frame.meta")
        FakeCapturer.made[0].fail("gdi32.BitBlt() failed")
        await until(lambda: len(FakeCapturer.made) == 2)
        FakeCapturer.made[1].fail("gdi32.BitBlt() failed")
        await until(lambda: len(FakeCapturer.made) == 3)
        FakeCapturer.made[2].emit()
        await brain.wait_for("media.frame.meta", count=2)

    seen = run(Brain(script))

    assert kinds(seen) == [events.CONNECTED, events.ERROR, events.CAPTURE_BACK, events.CLOSED]
    assert of(seen, events.ERROR)[0].data == {"code": "capture", "reason": "gdi32.BitBlt() failed"}
    assert [c.stopped for c in FakeCapturer.made] == [True, True, True]


def test_a_failure_from_capture_that_was_already_replaced_changes_nothing(monkeypatch):
    monkeypatch.setattr(session_module, "CAPTURE_RETRY_S", 0.01)

    async def script(brain, ws):
        old = FakeCapturer.made[0]
        HELD["session"]._restart_capture()
        old.fail("late")
        await asyncio.sleep(0.1)

    seen = run(Brain(script))

    assert kinds(seen) == [events.CONNECTED, events.CLOSED] and len(FakeCapturer.made) == 2


def test_a_new_request_does_not_wait_for_the_next_capture_retry(monkeypatch):
    monkeypatch.setattr(session_module, "CAPTURE_RETRY_S", 60.0)

    async def script(brain, ws):
        FakeCapturer.made[0].emit()
        await brain.wait_for("media.frame.meta")
        FakeCapturer.made[0].fail("gdi32.BitBlt() failed")
        await until(lambda: of(seen, events.ERROR))
        await HELD["session"].submit("what is on my screen?")
        assert len(FakeCapturer.made) == 2

    seen = []
    run(Brain(script), sink=seen)

    assert events.ERROR in kinds(seen)


def test_the_wait_between_capture_retries_grows_and_then_stays_put():
    waits = [session_module.capture_retry_delay(n) for n in (1, 2, 3, 4, 5, 6, 500)]

    assert waits == [1.0, 2.0, 4.0, 8.0, 10.0, 10.0, 10.0]


# ------------------------------------------------------------------ where a step points
def test_a_line_points_where_it_would_click_on_the_desktop():
    frame = Frame(b"", 1280, 720, 0.5, display=SIDE_DISPLAY)

    assert session_module.pointer_path("click 640 360", frame) == [(-959.2, 540.8)]
    assert session_module.pointer_path("drag 0 0 1279 719", frame) == [(-1919.2, 0.8), (-0.8, 1079.2)]
    assert session_module.pointer_path('type "hello"', frame) == []
    assert session_module.pointer_path("click here please", frame) == []
    assert session_module.pointer_path("click 640 360", None) == []


def test_in_act_mode_the_pointer_is_shown_before_the_click_runs(monkeypatch):
    monkeypatch.setattr(session_module, "POINTER_LEAD_S", 0.05)
    order = []

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await brain.wait_for("media.frame.meta")
        FakeExecutor.made[0].during = lambda: order.append("click")
        await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": "c1", "line": "click 10 10", "seq": frame.seq}]))
        await brain.wait_for("computer.command.results")

    seen = []
    run(Brain(script), mode=protocol.MODE_DRIVE, sink=Recorder(seen, order))

    assert order == ["pointer", "click"]


class Recorder(list):
    """An event sink that also notes when the pointer event arrived."""

    def __init__(self, seen, order):
        super().__init__()
        self.seen, self.order = seen, order

    def append(self, event):
        self.seen.append(event)
        if event.kind == events.POINTER:
            self.order.append("pointer")


def test_the_session_asks_the_brain_to_stop_confirming_only_when_told_to():
    asking, quiet = Brain(), Brain()

    run(asking)
    run_with(quiet, confirmations=False)

    assert asking.create["confirmations"] is True and quiet.create["confirmations"] is False


def run_with(brain: Brain, **options) -> list:
    seen = []

    async def main() -> None:
        async with serve(brain.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            cfg = SessionConfig(f"ws://127.0.0.1:{port}", TOKEN, display=1, **options)
            await asyncio.wait_for(Session(cfg, seen.append).run(), 10)

    asyncio.run(main())
    brain.check()
    return seen


def test_the_pointer_starts_where_the_mouse_is_unless_the_work_is_on_another_display(monkeypatch):
    install(monkeypatch, displays=(DISPLAY, SIDE_DISPLAY))
    monkeypatch.setattr(session_module, "cursor_position", lambda: (-77.0, 982.0))  # on the side display

    follows_the_mouse = session_module.pointer_home(0)
    same_display = session_module.pointer_home(2)
    other_display = session_module.pointer_home(1)

    assert follows_the_mouse == same_display == (-77.0, 982.0) and other_display == (960.0, 540.0)


def test_with_no_display_awake_the_pointer_still_has_somewhere_to_start(monkeypatch):
    def asleep(_index):
        raise RuntimeError("no active display")

    monkeypatch.setattr(session_module, "cursor_position", lambda: (5.0, 6.0))
    monkeypatch.setattr(session_module, "pick_display", asleep)

    assert session_module.pointer_home(1) == (5.0, 6.0)


# ------------------------------------------------------------------ all displays
LOWER_SIDE = session_module.DisplayGeometry(2, -1920, 136, 1920, 1080, 1.0, False)


def test_the_whole_desktop_covers_every_display_wherever_it_sits():
    desk = session_module.whole_desktop([DISPLAY, LOWER_SIDE])

    assert (desk.x, desk.y, desk.width_pt, desk.height_pt) == (-1920, 0, 3840, 1216)
    assert desk.display_id == session_module.WHOLE_DESKTOP_ID


def test_all_displays_means_the_whole_desktop_or_the_only_display(monkeypatch):
    install(monkeypatch, displays=(DISPLAY, LOWER_SIDE))

    both = session_module.chosen_display(session_module.DISPLAY_ALL)
    one = session_module.chosen_display(session_module.DISPLAY_ALL, [DISPLAY])
    second = session_module.chosen_display(2)

    assert both.width_pt == 3840 and one is DISPLAY and second is LOWER_SIDE
    with pytest.raises(RuntimeError, match="asleep or locked"):
        session_module.chosen_display(session_module.DISPLAY_ALL, [])


def test_a_picture_of_the_whole_desktop_keeps_each_display_as_sharp_as_alone():
    desk = session_module.whole_desktop([DISPLAY, LOWER_SIDE])
    wall = session_module.whole_desktop(
        [DISPLAY, *(session_module.DisplayGeometry(n, 1920 * n, 0, 1920, 1080, 1.0) for n in (1, 2, 3))]
    )

    assert session_module.capture_edge(DISPLAY, [DISPLAY]) == session_module.CAPTURE_MAX_EDGE
    assert session_module.capture_edge(desk, [DISPLAY, LOWER_SIDE]) == 2560
    assert session_module.capture_edge(wall, [DISPLAY] * 4) == session_module.CAPTURE_MAX_EDGE_ALL  # capped


def test_a_session_on_all_displays_captures_the_desktop_and_tells_the_brain_about_it_first(monkeypatch):
    install(monkeypatch, displays=(DISPLAY, LOWER_SIDE))
    brain = Brain()

    async def main() -> None:
        async with serve(brain.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            cfg = SessionConfig(f"ws://127.0.0.1:{port}", TOKEN, display=session_module.DISPLAY_ALL)
            await asyncio.wait_for(Session(cfg, lambda _event: None).run(), 10)

    asyncio.run(main())

    capturer = FakeCapturer.made[0]
    assert (capturer.display.x, capturer.display.width_pt, capturer.max_edge) == (-1920, 3840, 2560)
    assert capturer.fps == session_module.CAPTURE_FPS_ALL < session_module.CAPTURE_FPS
    assert [d["id"] for d in brain.create["displays"]] == [0, 1, 2]
    assert brain.create["displays"][0]["origin"] == [-1920, 0]


def test_a_click_in_a_picture_of_the_whole_desktop_lands_on_the_right_display():
    desk = session_module.whole_desktop([DISPLAY, LOWER_SIDE])
    frame = Frame(jpeg=b"", width=2560, height=811, t=0.0, display=desk)

    on_side = session_module.pointer_path("click 640 400", frame)[0]
    on_main = session_module.pointer_path("click 1920 360", frame)[0]

    assert on_side == pytest.approx((-959.2, 600.5), abs=1.0) and on_main == pytest.approx((960.8, 540.5), abs=1.0)


def test_on_all_displays_the_pointer_starts_where_the_mouse_is(monkeypatch):
    monkeypatch.setattr(session_module, "cursor_position", lambda: (-77.0, 982.0))

    assert session_module.pointer_home(session_module.DISPLAY_ALL) == (-77.0, 982.0)


# ------------------------------------------------------------------ the user's own mouse pointer
def pointer_script(lines, then=None):
    """Run each of `lines` in Act mode, noting where the real pointer is after each."""
    places = []

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        for n, line in enumerate(lines, 1):
            await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": f"c{n}", "line": line, "seq": frame.seq}]))
            await brain.wait_for("computer.command.results", count=n)
            places.append(FakeMouse.at)
        if then is not None:
            await then()
            places.append(FakeMouse.at)

    return script, places


def test_a_click_borrows_the_mouse_pointer_and_puts_it_back():
    script, places = pointer_script(["click 10 10", "double 20 20", "scroll 10 10 0 100"])

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert places == [FakeMouse.HOME] * 3 and FakeMouse.puts == [FakeMouse.HOME] * 3


def test_a_hover_keeps_the_pointer_until_the_request_ends():
    async def the_request_ends():
        await HELD["session"].return_pointer()

    script, places = pointer_script(["move 10 10", "type hello"], the_request_ends)

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert places == [FakeMouse.TARGET, FakeMouse.TARGET, FakeMouse.HOME]


def test_a_pointer_the_user_took_back_during_a_hover_is_left_where_they_put_it():
    async def the_user_moves_it_and_the_request_ends():
        FakeMouse.at = (900, 700)
        await HELD["session"].return_pointer()

    script, places = pointer_script(["move 10 10"], the_user_moves_it_and_the_request_ends)

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert places[-1] == (900, 700) and FakeMouse.puts == []


def test_a_held_mouse_button_keeps_the_pointer_and_letting_go_returns_it():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        executor = FakeExecutor.made[0]
        executor.during = lambda: setattr(executor.held, "button", "left")
        await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": "c1", "line": "move 10 10", "seq": frame.seq}]))
        await brain.wait_for("computer.command.results", count=1)
        places.append(FakeMouse.at)
        executor.during = lambda: setattr(executor.held, "button", None)
        await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": "c2", "line": "release all", "seq": frame.seq}]))
        await brain.wait_for("computer.command.results", count=2)
        places.append(FakeMouse.at)

    places = []

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert places == [FakeMouse.TARGET, FakeMouse.HOME]


def test_a_request_that_ends_while_a_hover_is_still_running_gets_the_pointer_back_after_it():
    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        session = HELD["session"]
        FakeExecutor.made[0].during = session.return_pointer  # the request ends mid-line
        await ws.send(brain_says("computer.commands", cmds=[{"cmd_id": "c1", "line": "move 10 10", "seq": frame.seq}]))
        await brain.wait_for("computer.command.results", count=1)

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert FakeMouse.at == FakeMouse.HOME and FakeMouse.puts == [FakeMouse.HOME]


def test_stopping_gives_the_pointer_back():
    async def stop():
        await HELD["session"].stop_task()

    script, places = pointer_script(["move 10 10"], stop)

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert places == [FakeMouse.TARGET, FakeMouse.HOME] and FakeMouse.puts == [FakeMouse.HOME]


def test_watch_mode_never_touches_the_mouse_pointer():
    script, places = pointer_script(["click 10 10", "move 10 10"])

    run(Brain(script))

    assert places == [FakeMouse.HOME] * 2 and FakeMouse.puts == []


@pytest.mark.parametrize("fails", [True, False])
def test_a_request_does_not_start_on_an_old_picture(monkeypatch, fails):
    monkeypatch.setattr(session_module, "CAPTURE_RETRY_S", 0.01)

    async def script(brain, _ws):
        capturer = FakeCapturer.made[0]
        capturer.taken_at = -1.0
        capturer.emit()  # from the last request
        await brain.wait_for("media.frame.meta")
        FakeCapturer.blind = True  # the screen is locked
        if fails:
            capturer.fail("BitBlt: Access is denied.")
        await HELD["session"].submit("open notepad")

    brain = Brain(script)

    seen = run(brain, mode=protocol.MODE_DRIVE)

    assert brain.of("input.text.append") == []
    assert "cannot see the screen" in of(seen, events.STOPPED)[0].text
    assert [e.data["code"] for e in of(seen, events.ERROR)][-1] == "screen"


def test_no_step_runs_while_the_screen_cannot_be_seen(monkeypatch):
    monkeypatch.setattr(session_module, "CAPTURE_RETRY_S", 5.0)

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        FakeCapturer.made[0].fail("BitBlt: Access is denied.")
        await asyncio.sleep(0.02)
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame) | {"mode": "drive"}]))
        await brain.wait_for("computer.command.results")

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["c1"]["error"] == session_module.BLIND and FakeExecutor.made[0].ran == []


# ------------------------------------------------------------------ the user said something the planner has not read
def test_steps_planned_before_something_was_said_do_not_run_until_it_was_read():
    """Claude Code may write several lists of steps at once: none of them may run."""

    async def script(brain, ws):
        frame, session = FakeCapturer.made[0].emit(), HELD["session"]
        await session.hold_steps(True)
        for number, name in enumerate(("first list", "second list"), 1):
            await ws.send(brain_says("computer.commands", cmds=[click(name, frame) | {"mode": "drive"}]))
            await brain.wait_for("computer.command.results", count=number)
            await ws.send(brain_says("computer.label.updated", label="Listening"))
        let_go = {"cmd_id": "let-go", "line": "release mouse", "seq": frame.seq, "mode": "drive"}
        await ws.send(brain_says("computer.commands", cmds=[let_go]))
        await brain.wait_for("computer.command.results", count=3)
        await session.hold_steps(False)
        await ws.send(brain_says("computer.commands", cmds=[click("new", frame) | {"mode": "drive"}]))
        await brain.wait_for("computer.command.results", count=4)

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert [results(brain)[name]["error"] for name in ("first list", "second list")] == [session_module.HELD_BACK] * 2
    assert results(brain)["let-go"]["ok"] is True and results(brain)["new"]["ok"] is True
    assert len(FakeExecutor.made[0].ran) == 2


def test_a_planner_that_never_reports_reading_it_does_not_stay_stuck(monkeypatch):
    monkeypatch.setattr(session_module, "HOLD_STEPS_S", 0.05)

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await HELD["session"].hold_steps(True)
        await asyncio.sleep(0.1)
        await ws.send(brain_says("computer.commands", cmds=[click("c1", frame) | {"mode": "drive"}]))
        await brain.wait_for("computer.command.results")

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["c1"]["ok"] is True


def test_a_long_wait_ends_when_the_user_says_something():
    took = []

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        began = time.monotonic()
        wait = {"cmd_id": "w", "line": "wait 3000", "seq": frame.seq, "mode": "drive"}
        await ws.send(brain_says("computer.commands", cmds=[wait, click("after", frame) | {"mode": "drive"}]))
        await asyncio.sleep(0.2)
        await HELD["session"].hold_steps(True)
        await brain.wait_for("computer.command.results", count=2)
        took.append(time.monotonic() - began)

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert took[0] < 1.0 and results(brain)["w"]["ok"] is True
    assert results(brain)["after"]["error"] == session_module.HELD_BACK


@pytest.mark.parametrize(
    ("line", "ran"), [('type "best puzzle games\\n"', False), ("press win+d", True), ("click 5 5", True)]
)
def test_nothing_is_typed_while_the_desktop_has_the_keyboard(monkeypatch, line, ran):
    """Typing there picks an icon by its first letters and Enter opens it: a search once started a game."""

    async def script(brain, ws):
        monkeypatch.setattr(session_module.desk, "typing_picks_an_icon", lambda: True)
        frame = FakeCapturer.made[0].emit()
        await ws.send(
            brain_says("computer.commands", cmds=[{"cmd_id": "c1", "line": line, "seq": frame.seq, "mode": "drive"}])
        )
        await brain.wait_for("computer.command.results")

    brain = Brain(script)

    run(brain, mode=protocol.MODE_DRIVE)

    assert results(brain)["c1"].get("error") == (None if ran else session_module.NO_TEXT_FIELD)
    assert len(FakeExecutor.made[0].ran) == int(ran)
