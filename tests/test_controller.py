import logging
import threading
import time
from types import SimpleNamespace
from typing import ClassVar

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from freefall_win import brainproc, events, protocol, report, settings, speech_control
from freefall_win import controller as controller_module
from freefall_win.claude_engine import SOURCE as CLAUDE
from freefall_win.controller import AUDIO, HEARD, Controller
from freefall_win.events import UiEvent
from freefall_win.ui import screens
from freefall_win.ui.agent_cursor import GLIDE_MS
from freefall_win.ui.parachute import REACH

ACCEPTED = settings.Settings(accepted_planners=("codex", "claude"), display=1)
WITH_CLAUDE = ACCEPTED.with_(planner=settings.PLANNER_CLAUDE)
SPEECH = b"\x00\x00" * 24000


class FakeRunner:
    made: ClassVar[list["FakeRunner"]] = []

    def __init__(self, cfg=None, sink=None):
        self.cfg, self.sink, self.calls = cfg, sink, []
        FakeRunner.made.append(self)

    def start(self):
        return self

    def prepare(self):
        self.calls.append(("prepare",))

    def submit(self, text):
        self.calls.append(("submit", text))

    def confirm(self, confirm_id, approved):
        self.calls.append(("confirm", confirm_id, approved))

    def stop_task(self):
        self.calls.append(("stop_task",))

    def hold_steps(self, holding):
        self.calls.append(("hold_steps", holding))

    def steps_announced(self, lines):
        self.announced = lines

    def return_pointer(self):
        self.returned_pointer = getattr(self, "returned_pointer", 0) + 1

    def close(self):
        self.calls.append(("close",))


class FakeClaude:
    made: ClassVar[list["FakeClaude"]] = []

    def __init__(self, task, port, work_dir, sink, model, host=None, mode=""):
        self.task, self.port, self.model, self.sink, self.host, self.mode = task, port, model, sink, host, mode
        self.running, self.stops = True, 0
        self.takes_more, self.told = True, []  # what the user said while it worked
        FakeClaude.made.append(self)

    def start(self):
        return self

    def stop(self):
        self.stops += 1
        self.running = False

    def tell(self, number, text):
        if self.takes_more:
            self.told.append((number, text))
        return self.takes_more


class FakeHost:
    made: ClassVar[list["FakeHost"]] = []

    def __init__(self):
        self.warmed, self.discards = [], 0
        FakeHost.made.append(self)

    def warm(self, port, work_dir, model):
        self.warmed.append((port, model))

    def discard(self, process=None):
        self.discards += 1


class FakeRecorder:
    def __init__(self):
        self.recording, self.pcm, self.fail, self.deaf = False, SPEECH, None, False
        self.ready = False  # the microphone is open, or about to be
        self.first_sound_s = 0.1

    @property
    def problem(self):
        return self.fail if self.fail and self.ready else ""

    @property
    def hears(self):
        return self.ready and not self.deaf and not self.fail

    def get_ready(self):
        self.ready = True

    def forget(self):
        self.recording = self.ready = False

    def start(self):
        self.recording = self.ready = True

    def level(self):
        return 0.5

    def stop(self):
        was = self.recording
        self.forget()
        return self.pcm if was and not self.deaf else b""


class FakeListener:
    def __init__(self, on_utterance):
        self.on_utterance, self.listening, self.paused, self.fail = on_utterance, False, False, None
        self.stalled, self.starts, self.loudest = False, 0, 0.0

    def take_loudest(self):
        return self.loudest

    def start(self):
        if self.fail:
            raise controller_module.voice.VoiceError(self.fail)
        self.listening, self.starts = True, self.starts + 1

    def stop(self):
        self.listening = False

    def pause(self, paused):
        self.paused = paused


class FakeUpdater(QObject):
    said = Signal(str, str, str)
    offered = Signal(str)
    leaving = Signal()

    def __init__(self, idle):
        super().__init__()
        self.idle, self.asks, self.automatic, self.stopped = idle, 0, None, False

    def start(self, automatic):
        self.automatic = automatic

    set_automatic = start

    def ask(self):
        self.asks += 1

    def stop(self):
        self.stopped = True


class HandTimer(speech_control.QTimer):
    """One-shot timers wait until the test calls `later`, however slow the machine is."""

    due: ClassVar[list] = []

    @staticmethod
    def singleShot(after_ms, start):
        HandTimer.due.append((after_ms, start))


class World:
    """What the controller touches outside itself, recorded."""

    def __init__(self):
        self.saved, self.restarts, self.asked, self.answers = [], [], [], []
        self.key_down, self.now, self.hotkey_free = False, 100.0, True
        self.stopped_brains, self.quits, self.heard = [], 0, None
        self.not_allowed = ""  # why the system would not let a request run
        self.speech = []  # what the speech model was told


@pytest.fixture
def world(qapp, tmp_path, monkeypatch):
    world = World()
    FakeRunner.made, FakeClaude.made, FakeHost.made = [], [], []
    world.pointed = []
    HandTimer.due = []
    monkeypatch.setattr(speech_control, "QTimer", HandTimer)
    monkeypatch.setattr(controller_module, "pointer_home", lambda _display: (640, 480))
    monkeypatch.setattr(controller_module.desk, "move_window", lambda _hwnd, x, y: world.pointed.append((x, y)))
    monkeypatch.setattr(controller_module, "ClaudeHost", FakeHost)
    monkeypatch.setattr(controller_module, "Updater", FakeUpdater)
    desk = controller_module.desk
    monkeypatch.setattr(desk, "not_allowed", lambda _acting: world.not_allowed)
    monkeypatch.setattr(desk, "set_click_through", lambda _hwnd, _on: None)
    monkeypatch.setattr(desk, "hide_from_capture", lambda _hwnd: None)
    monkeypatch.setattr(desk, "foreground_window", lambda: 0)
    monkeypatch.setattr(desk, "restore_foreground", lambda _hwnd: None)
    monkeypatch.setattr(desk, "take_foreground", lambda _hwnd: True)
    monkeypatch.setattr(desk, "register_hotkey", lambda *_a: world.hotkey_free)
    monkeypatch.setattr(desk, "unregister_hotkey", lambda _id: None)
    monkeypatch.setattr(desk, "key_is_down", lambda _vk: world.key_down)
    monkeypatch.setattr(speech_control.time, "monotonic", lambda: world.now)
    monkeypatch.setattr(controller_module.settings, "save", world.saved.append)
    monkeypatch.setattr(controller_module.settings, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(controller_module.settings, "log_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(controller_module.voice, "Recorder", FakeRecorder)
    monkeypatch.setattr(controller_module.voice, "Listener", FakeListener)
    monkeypatch.setattr(controller_module.voice, "warm", lambda _model: None)
    monkeypatch.setattr(controller_module.voice, "wake", lambda _model: world.speech.append("wake"))
    monkeypatch.setattr(controller_module.voice, "rest", lambda: world.speech.append("rest"))
    monkeypatch.setattr(controller_module.voice, "speech_problem", lambda _model: None)
    monkeypatch.setattr(controller_module, "ClaudeRun", FakeClaude)
    monkeypatch.setattr(controller_module, "SessionRunner", FakeRunner)
    monkeypatch.setattr(controller_module.brainproc, "stop", world.stopped_brains.append)
    monkeypatch.setattr(
        Controller, "_ask", lambda _self, title, _q: (world.asked.append(title), world.answers.pop(0))[1]
    )
    return world


def make(world, monkeypatch, current=ACCEPTED, *, connected=True, real_restart=False) -> Controller:
    monkeypatch.setattr(controller_module.settings, "load", lambda: current)
    if not real_restart:
        monkeypatch.setattr(Controller, "_restart", lambda _self, *, new_brain: world.restarts.append(new_brain))
    app = SimpleNamespace(
        quit=lambda: setattr(world, "quits", world.quits + 1), installNativeEventFilter=lambda _f: None
    )
    ctl = Controller(app)
    if connected:
        ctl._runner, ctl._brain = FakeRunner(), SimpleNamespace(port=4321, url="ws://x", owner_token="t")
        say(ctl, events.CONNECTED, "fake:demo")
        say(ctl, events.LABEL, "Listening")
    return ctl


def say(ctl, kind, text="", **data):
    ctl._on_event(ctl._generation, UiEvent(kind, text, data))


def card(ctl) -> tuple[str, str]:
    return ctl.hud.state.text(), "" if ctl.hud.body.isHidden() else ctl.hud.body.text()


# ------------------------------------------------------------------ the brain plans (ChatGPT plan)
def test_a_request_goes_to_the_brain_and_its_answer_is_shown(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("  what is on my screen?  ")
    say(ctl, events.TASK, "what is on my screen?", state="active")
    say(ctl, events.LABEL, "Thinking")
    say(ctl, events.COMMAND, "scroll 10 10 0 100", dry_run=True, error=None)
    step = ctl.hud.step.text()
    say(ctl, events.SAY, "A photo of a car.")
    say(ctl, events.LABEL, "Listening")

    assert ctl._runner.calls == [("submit", "what is on my screen?")] and FakeClaude.made == []
    assert step == "plan: scroll 10 10 0 100"
    assert card(ctl)[0] == "Planned only" and card(ctl)[1].endswith("A photo of a car.") and not ctl._busy


def test_a_resting_label_already_on_its_way_does_not_end_a_new_request(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Listening")

    assert ctl._busy and card(ctl)[0] == "Thinking"


def test_a_model_error_ends_the_request_as_a_problem(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("open notepad")
    say(ctl, events.TASK, "open notepad", state="active")
    say(ctl, events.LABEL, "Thinking")
    say(ctl, events.ERROR, "Codex error: usage limit, try again at 7:58 PM.")
    say(ctl, events.LABEL, "Listening")

    assert card(ctl) == ("Problem", "Codex error: usage limit, try again at 7:58 PM.") and not ctl._busy


def test_a_request_refused_before_any_work_ends_at_once(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("open notepad")
    say(ctl, events.ERROR, "A task is already running.")

    assert card(ctl) == ("Problem", "A task is already running.") and not ctl._busy


def test_a_finished_task_without_spoken_answer_shows_its_last_note(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Working")
    say(ctl, events.COMMAND, "press return", dry_run=False, error="denied")
    step = ctl.hud.step.text()
    say(ctl, events.TASK, "open notepad", state="done", notes=["searched", "Notepad is open."])
    say(ctl, events.LABEL, "Idle")

    # The card is narrow, so the end of a long step line may be cut short.
    assert step.startswith("not run: press return (") and card(ctl) == ("Done", "Notepad is open.")


def test_a_safety_block_is_shown_as_the_problem(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("delete everything")
    say(ctl, events.LABEL, "Working")
    say(ctl, events.BLOCKED, "That would delete files.")
    say(ctl, events.LABEL, "Idle")

    assert card(ctl) == ("Problem", "That would delete files.")


def test_stopping_shows_stopped_not_a_problem(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Working")

    ctl.stop()
    say(ctl, events.STOPPED, "Stopped.")
    say(ctl, events.LABEL, "Idle")

    assert ("stop_task",) in ctl._runner.calls and card(ctl) == ("Stopped", "Stopped.")


def test_a_second_request_while_one_runs_is_ignored_and_the_bar_stays_shut(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("first")

    ctl.submit("second")
    ctl.open_prompt()

    assert ctl._runner.calls == [("submit", "first")] and not ctl.prompt.isVisible()


def test_a_request_before_the_brain_is_up_says_so(world, monkeypatch):
    ctl = make(world, monkeypatch, connected=False)

    ctl.submit("open notepad")

    assert card(ctl) == ("Starting", "Freefall is still starting. Try again in a moment.") and not ctl._busy


def test_losing_the_brain_ends_the_request_and_points_at_restart(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")

    say(ctl, events.CLOSED, "The brain closed the session: going away")

    assert card(ctl)[0] == "Problem" and "Restart" in card(ctl)[1] and not ctl._busy and not ctl._ready


def test_events_from_a_replaced_session_are_ignored(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")

    ctl._on_event(ctl._generation - 1, UiEvent(events.CLOSED, "old session"))

    assert ctl._busy and ctl._ready


def test_an_error_with_no_request_running_is_shown_by_itself(world, monkeypatch):
    ctl = make(world, monkeypatch)

    say(ctl, events.ERROR, "Esc twice is not available: hook refused", code="monitor")

    assert card(ctl) == ("Problem", "Esc twice is not available: hook refused")


def test_losing_the_screen_while_idle_shows_no_card(world, monkeypatch):
    ctl = make(world, monkeypatch)

    say(ctl, events.ERROR, "Screen capture stopped.", code="capture", reason="gdi32.BitBlt() failed")

    assert not ctl.hud.isVisible()


def test_a_request_made_while_the_screen_is_lost_ends_with_that_problem(world, monkeypatch):
    ctl = make(world, monkeypatch)
    say(ctl, events.ERROR, "Screen capture stopped.", code="capture")

    ctl.submit("what is on my screen?")
    say(ctl, events.LABEL, "Thinking")
    say(ctl, events.SAY, "A desktop.")
    say(ctl, events.LABEL, "Listening")

    assert card(ctl) == ("Problem", "Screen capture stopped.")


def test_a_screen_that_came_back_is_no_longer_a_problem(world, monkeypatch):
    ctl = make(world, monkeypatch)
    say(ctl, events.ERROR, "Screen capture stopped.", code="capture")
    say(ctl, events.CAPTURE_BACK)

    ctl.submit("what is on my screen?")
    say(ctl, events.LABEL, "Thinking")
    say(ctl, events.SAY, "A desktop.")
    say(ctl, events.LABEL, "Listening")

    assert card(ctl) == ("Done", "A desktop.")


def test_in_watch_mode_the_card_says_the_steps_were_only_planned(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Working")
    say(ctl, events.COMMAND, "press win", ok=True, dry_run=True)
    say(ctl, events.SAY, "Opened Notepad.")
    say(ctl, events.LABEL, "Listening")

    label, text = card(ctl)
    assert label == "Planned only" and text.startswith(report.PLANNED_ONLY) and "Opened Notepad." in text


def test_a_plan_from_the_last_request_does_not_mark_the_next_one(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Working")
    say(ctl, events.COMMAND, "press win", ok=True, dry_run=True)
    say(ctl, events.LABEL, "Listening")

    ctl.submit("what is on my screen?")
    say(ctl, events.LABEL, "Thinking")
    say(ctl, events.SAY, "A desktop.")
    say(ctl, events.LABEL, "Listening")

    assert card(ctl) == ("Done", "A desktop.")


def test_the_log_keeps_why_capture_stopped(world, monkeypatch):
    event = UiEvent(events.ERROR, "Screen capture stopped.", {"code": "capture", "reason": "gdi32.BitBlt() failed"})

    assert report.log_line(event) == "error Screen capture stopped. [gdi32.BitBlt() failed]"


# ------------------------------------------------------------------ Claude Code plans
def test_with_claude_the_request_goes_to_claude_code_and_only_its_end_finishes(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)

    ctl.submit("open notepad")
    claude = FakeClaude.made[0]
    say(ctl, events.LABEL, "Thinking", source=CLAUDE)
    say(ctl, events.ENGINE, "Looking at the screen")
    say(ctl, events.LABEL, "Working")
    say(ctl, events.LABEL, "Idle")  # the brain rests between Claude's steps
    still_busy = ctl._busy
    say(ctl, events.SAY, "Notepad is open.")
    claude.running = False
    say(ctl, events.LABEL, "Idle", source=CLAUDE)

    assert (claude.task, claude.port, claude.model) == ("open notepad", 4321, "sonnet")
    assert ctl._runner.calls == [("prepare",)]  # the session gets ready; the request itself goes to Claude Code
    assert still_busy and card(ctl) == ("Done", "Notepad is open.")


def test_escape_twice_also_stops_claude_code(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("open notepad")
    claude = FakeClaude.made[0]

    say(ctl, events.STOPPED, "Stopped: Esc twice.")
    say(ctl, events.LABEL, "Idle", source=CLAUDE)

    assert claude.stops == 1 and card(ctl) == ("Stopped", "Stopped: Esc twice.")


def test_a_pause_shows_on_the_card_and_does_not_end_the_request(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("open notepad")

    say(ctl, events.PAUSED, "Waiting for you to finish.")
    say(ctl, events.LABEL, "Working")  # the planner asks for its next step: still waiting for the user
    paused, tag, step = ctl.hud.state.text(), ctl.cursor.tag, ctl.hud.step.text()
    say(ctl, events.RESUMED)
    say(ctl, events.LABEL, "Working")

    assert (paused, tag) == ("Paused", "Paused") and step.startswith("Waiting for you")
    assert ctl.hud.state.text() == "Working" and ctl._busy and FakeClaude.made[0].stops == 0


def test_the_card_names_the_step_that_runs_now_in_plain_words(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE.with_(mode=protocol.MODE_DRIVE, drive_consent=True))
    ctl.submit("open notepad")
    lines, seen = ("click 5 5", 'type "my secret"', "press ctrl+s"), []

    def now():
        seen.append((ctl.hud.state.text(), ctl.cursor.tag, ctl.hud.marks.steps))

    say(ctl, events.ENGINE, "click 5 5; ...", lines=lines)
    say(ctl, events.ENGINE, "Looking at the screen")  # asked for in the same breath
    say(ctl, events.LABEL, "Working")
    now()
    for line in lines:
        say(ctl, events.COMMAND, line, dry_run=False, error=None)
        now()

    assert seen == [
        ("Clicking", "Click", 0),
        ("Typing", "Typing", 1),
        ("Pressing Ctrl+S", "Ctrl+S", 2),
        ("Looking at the screen", "Looking", 3),
    ]
    assert ctl._runner.announced == lines and ctl.hud.step.text() == "open notepad"  # what it is all for


def test_a_step_that_did_not_run_is_explained_until_the_next_one_works(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("open notepad")

    say(ctl, events.COMMAND, "click 5 5", dry_run=False, error="denied")
    failed = ctl.hud.step.text()
    say(ctl, events.COMMAND, "click 6 6", dry_run=False, error=None)

    assert failed.startswith("not run: click 5 5 (") and ctl.hud.step.text() == "open notepad"


def test_the_card_stays_paused_while_lines_are_given_up_and_shows_the_request_again_after(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE.with_(mode=protocol.MODE_DRIVE, drive_consent=True))
    ctl.submit("open notepad")
    say(ctl, events.PAUSED, "Waiting for you to finish.")
    why = ctl.hud.step.text()

    say(ctl, events.COMMAND, "click 5 5", dry_run=False, error="paused")  # it waited too long for them
    say(ctl, events.ENGINE, "press a", lines=("press a",))
    paused = ctl.hud.state.text(), ctl.hud.step.text(), ctl.cursor.tag
    say(ctl, events.RESUMED)

    assert why.startswith("Waiting for you") and paused == ("Paused", why, "Paused")
    assert (ctl.hud.state.text(), ctl.hud.step.text()) == ("Working", "open notepad")


def test_in_watch_mode_the_card_does_not_say_that_it_clicks(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE.with_(mode=protocol.MODE_DRY_RUN))
    ctl.submit("open notepad")

    say(ctl, events.COMMAND, "click 5 5", dry_run=True, error=None)

    assert ctl.hud.state.text() == "Planning" and ctl.hud.step.text() == "plan: click 5 5"


def test_a_pause_with_no_request_running_shows_nothing(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)

    say(ctl, events.PAUSED, "Waiting for you to finish.")

    assert not ctl.hud.isVisible() and not ctl._paused


@pytest.mark.parametrize(("chosen", "resumes"), [(WITH_CLAUDE, True), (ACCEPTED, False)])
def test_only_claude_code_carries_on_after_a_pause(world, monkeypatch, chosen, resumes):
    brains(monkeypatch)
    ctl = make(world, monkeypatch, chosen, connected=False, real_restart=True)

    ctl._restart(new_brain=True)

    assert wait_until(lambda: ctl._runner is not None) and ctl._runner.cfg.resumes is resumes


def test_the_stop_command_stops_claude_code_and_the_input(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("open notepad")

    ctl.stop()

    assert FakeClaude.made[0].stops == 1 and ("stop_task",) in ctl._runner.calls


def test_a_claude_code_error_is_the_problem(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("open notepad")

    say(ctl, events.ERROR, "Claude Code is not installed (the `claude` command).")
    FakeClaude.made[0].running = False
    say(ctl, events.LABEL, "Idle", source=CLAUDE)

    assert card(ctl) == ("Problem", "Claude Code is not installed (the `claude` command).")


# ------------------------------------------------------------------ consent
def test_the_first_request_asks_who_may_see_the_screen_and_no_means_nothing_is_sent(world, monkeypatch):
    ctl = make(world, monkeypatch, settings.Settings(display=1))
    world.answers = [False]

    ctl.submit("open notepad")

    assert world.asked == ["Before the first request"] and ctl._runner.calls == [] and world.saved == []


def test_yes_to_the_first_request_is_remembered(world, monkeypatch):
    ctl = make(world, monkeypatch, settings.Settings(display=1))
    world.answers = [True]

    ctl.submit("open notepad")
    say(ctl, events.TASK, "open notepad", state="done", notes=["done"])
    say(ctl, events.LABEL, "Idle")
    ctl.submit("again")

    assert world.saved[-1].accepted_planners == ("codex",) and world.asked == ["Before the first request"]
    assert [c for c in ctl._runner.calls if c[0] == "submit"] == [("submit", "open notepad"), ("submit", "again")]


def test_act_mode_needs_a_yes_the_first_time(world, monkeypatch):
    ctl = make(world, monkeypatch)
    world.answers = [False, True]

    ctl._toggle_mode()
    refused = (ctl.settings.effective_mode, list(world.restarts))
    ctl._toggle_mode()

    assert refused == (protocol.MODE_DRY_RUN, [])
    assert ctl.settings.effective_mode == protocol.MODE_DRIVE and ctl.settings.drive_consent
    assert world.restarts == [False] and ctl.prompt.mode_chip.text() == "Act"


def test_going_back_to_watch_and_to_act_again_does_not_ask_twice(world, monkeypatch):
    ctl = make(world, monkeypatch, ACCEPTED.with_(mode=protocol.MODE_DRIVE, drive_consent=True))

    ctl._toggle_mode()
    ctl._toggle_mode()

    assert world.asked == [] and world.restarts == [False, False]
    assert ctl.settings.effective_mode == protocol.MODE_DRIVE


def test_declining_after_speaking_takes_the_transcribing_card_down(world, monkeypatch):
    ctl = make(world, monkeypatch, settings.Settings(display=1))
    world.answers = [False]
    ctl.hud.show_busy("Transcribing")

    say(ctl, HEARD, "open notepad")

    assert not ctl.hud.isVisible() and ctl._runner.calls == []


# ------------------------------------------------------------------ what is logged
@pytest.mark.parametrize(
    "event, kept",
    [
        (UiEvent(events.COMMAND, 'type "my password is hunter2"'), "command type (29 chars)"),
        (UiEvent(events.SAY, "Your inbox shows a message from Dana."), "say (37 chars)"),
        (UiEvent(HEARD, "email my landlord"), "heard (17 chars)"),
        (UiEvent(events.CONFIRM, "press return"), "confirm (12 chars)"),
        (UiEvent(events.LABEL, "Working"), "label Working"),
        (UiEvent(events.ERROR, "Model call failed:\nusage limit"), "error Model call failed: usage limit"),
    ],
)
def test_the_log_keeps_no_typed_spoken_or_on_screen_text(event, kept):
    assert report.log_line(event) == kept


def test_a_problem_with_this_computers_own_hooks_does_not_end_a_request(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")

    say(ctl, events.ERROR, "Esc twice is not available: timed out", code="monitor")

    assert ctl._busy and card(ctl)[0] == "Thinking"


# ------------------------------------------------------------------ settings
def test_switching_planner_restarts_the_brain_and_a_display_only_the_session(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl._toggle_planner()
    ctl.tray.display_chosen.emit(2)
    ctl.tray.display_chosen.emit(2)

    assert ctl.settings.planner == settings.PLANNER_CLAUDE and world.restarts == [True, False]
    assert ctl.prompt.planner_chip.text() == "Claude Code"


def test_settings_that_cannot_be_saved_are_reported_but_still_used(world, monkeypatch):
    ctl = make(world, monkeypatch)

    def refuse(_settings):
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(controller_module.settings, "save", refuse)

    ctl._choose_planner(settings.PLANNER_CLAUDE)

    assert "Permission denied" in card(ctl)[1] and ctl.settings.planner == settings.PLANNER_CLAUDE


# ------------------------------------------------------------------ questions
def test_a_question_from_the_brain_is_answered_through_the_card(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Working")

    say(ctl, events.CONFIRM, "press return", confirm_id="q1", countdown_s=30)
    waiting = card(ctl)
    ctl.hud.allow_button.click()

    assert waiting == ("Allow this step?", "press return")
    assert ("confirm", "q1", True) in ctl._runner.calls and card(ctl)[0] == "Working"


def test_saying_no_goes_back_to_thinking(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")
    say(ctl, events.CONFIRM, "press return", confirm_id="q1", countdown_s=30)

    ctl.hud.deny_button.click()

    assert ("confirm", "q1", False) in ctl._runner.calls and card(ctl)[0] == "Thinking"


# ------------------------------------------------------------------ shortcut and voice
def tap(ctl, world):
    world.key_down = True
    ctl._hotkey_pressed()
    world.key_down = False
    ctl._poll_hotkey()


def test_a_tap_opens_the_bar_and_a_second_tap_closes_it(world, monkeypatch):
    ctl = make(world, monkeypatch)

    tap(ctl, world)
    opened = ctl.prompt.isVisible()
    tap(ctl, world)

    assert opened and not ctl.prompt.isVisible() and not ctl._hotkey_timer.isActive()


def test_what_there_is_to_say_while_the_bar_is_open_is_said_in_the_bar(world, monkeypatch):
    ctl = make(world, monkeypatch)
    on_the_phone = []
    ctl.hud.says.connect(lambda card: on_the_phone.append(card.text))
    ctl.open_prompt()
    ctl.prompt.field.setText("sort my")

    ctl._notice("The microphone is gone.")

    assert ctl.prompt.isVisible() and ctl.prompt.field.text() == "sort my" and not ctl.hud.isVisible()
    assert ctl.prompt.note.text() == "The microphone is gone." == on_the_phone[-1]


def test_the_bar_makes_room_for_a_card(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.open_prompt()

    ctl.hud.show_busy("Thinking")  # a request from the phone

    assert ctl.hud.isVisible() and not ctl.prompt.isVisible()


def test_the_listening_sign_is_gone_as_soon_as_the_bar_or_a_card_is_there(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()
    ctl._sync_pill()
    shown = [pill.isVisible() for pill in ctl._pills.all]
    ctl.open_prompt()
    with_bar = [pill.isVisible() for pill in ctl._pills.all]
    ctl.prompt.close_bar()
    ctl._sync_pill()
    ctl._notice("Something to read.")

    assert any(shown) and not any(with_bar) and not any(pill.isVisible() for pill in ctl._pills.all)


def test_the_speech_model_rests_after_a_quiet_while_and_is_there_again_for_the_next_words(world, monkeypatch):
    monkeypatch.setattr(controller_module.desk, "SPEECH_RESTS_AFTER_S", 300)
    ctl = make(world, monkeypatch)
    ctl._speech_waits = True
    ctl._load_speech()
    loaded = ctl._rest_timer.isActive(), ctl._rest_timer.isSingleShot(), ctl._rest_timer.interval()

    ctl._rest_speech()
    rested = list(world.speech)
    tap(ctl, world)  # typing needs no speech
    typed = list(world.speech)
    ctl.prompt.close_bar()
    world.key_down = True
    ctl._hotkey_pressed()
    hold(ctl, world)
    ctl._rest_speech()  # not while somebody speaks
    speaking = list(world.speech)
    ctl.recorder.pcm = b""
    release(ctl, world)

    assert loaded == (True, True, 300_000)
    assert rested == typed == ["rest"] and speaking == ["rest", "wake"] and ctl._rest_timer.isActive()


def test_the_speech_model_stays_while_freefall_always_listens(world, monkeypatch):
    monkeypatch.setattr(controller_module.desk, "SPEECH_RESTS_AFTER_S", 300)
    ctl = make(world, monkeypatch, LISTENING)

    ctl._rest_speech()

    assert world.speech == [] and ctl._rest_timer.isActive()


def test_a_tap_while_a_task_runs_stops_it(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")

    tap(ctl, world)

    assert ("stop_task",) in ctl._runner.calls and not ctl.prompt.isVisible()


def hold(ctl, world, seconds=0.5):
    """The shortcut stays down, and Freefall looks every now and then."""
    for _ in range(round(seconds / 0.025)):
        world.now += 0.025
        ctl._poll_hotkey()


def release(ctl, world):
    """Every hold ends with this, or it goes on into the next test."""
    world.key_down = False
    ctl._poll_hotkey()


def test_a_tap_while_freefall_stands_still_is_not_taken_for_talking(world, monkeypatch):
    """On a Mac the release is only known once it is handled, and that is after the look that was due meanwhile."""
    ctl = make(world, monkeypatch)
    world.key_down = True
    ctl._hotkey_pressed()
    hold(ctl, world, 0.05)

    world.now += 2.0
    ctl._poll_hotkey()
    recording = ctl.recorder.recording
    world.key_down = False
    ctl._poll_hotkey()

    assert not recording and ctl.prompt.isVisible()


def hold_and_release(ctl, world):
    world.key_down = True
    ctl._hotkey_pressed()
    hold(ctl, world, 0.25)  # not long enough yet
    early = ctl.recorder.recording
    hold(ctl, world, 0.25)
    listening = (ctl.recorder.recording, ctl.hud.state.text())
    ctl._poll_hotkey()  # still held: keeps recording
    world.key_down = False
    ctl._poll_hotkey()
    return early, listening


def test_holding_the_shortcut_records_and_the_words_become_the_request(world, monkeypatch):
    ctl = make(world, monkeypatch)
    monkeypatch.setattr(
        controller_module.voice, "transcribe_in_background", lambda _m, _pcm, on_text, _err: on_text("open notepad")
    )

    early, listening = hold_and_release(ctl, world)

    assert early is False and listening == (True, "Listening")
    assert ctl._runner.calls == [("submit", "open notepad")] and not ctl.recorder.recording


def test_the_microphone_opens_before_a_hold_counts_as_talking_and_a_tap_leaves_it_alone(world, monkeypatch):
    """The first word is said while the shortcut could still be a tap. A real tap is over sooner."""
    ctl = make(world, monkeypatch)
    world.key_down = True
    ctl._hotkey_pressed()

    hold(ctl, world, 0.05)
    in_a_tap = ctl.recorder.ready
    hold(ctl, world, 0.15)
    in_a_slow_tap = (ctl.recorder.ready, ctl.recorder.recording)
    release(ctl, world)

    assert not in_a_tap and in_a_slow_tap == (True, False)
    assert not ctl.recorder.ready and ctl.prompt.isVisible()  # closed again, and the tap still did its work


def test_no_microphone_is_opened_for_speech_that_could_not_become_text(world, monkeypatch):
    ctl = make(world, monkeypatch)
    monkeypatch.setattr(controller_module.voice, "speech_problem", lambda _m: "The speech model is not downloaded.")
    world.key_down = True
    ctl._hotkey_pressed()

    hold(ctl, world, 0.2)
    opened = ctl.recorder.ready
    release(ctl, world)

    assert not opened


def test_listening_is_only_shown_once_the_microphone_hears(world, monkeypatch):
    """On a Mac the first sound came 0.6 s after the microphone was opened: what was said until then was lost."""
    ctl = make(world, monkeypatch)
    ctl.recorder.deaf = True
    world.key_down = True
    ctl._hotkey_pressed()

    hold(ctl, world, 0.7)
    before = ctl.recorder.recording, ctl.hud.isVisible()
    ctl.recorder.deaf = False
    hold(ctl, world, 0.05)
    after = ctl.hud.isVisible(), ctl.hud.state.text()
    release(ctl, world)

    assert before == (True, False) and after == (True, "Listening")


@pytest.mark.parametrize(("held", "words"), [(1.0, "was not ready"), (3.0, "No sound")])
def test_talking_into_a_microphone_that_hears_nothing_is_not_dropped_in_silence(world, monkeypatch, held, words):
    ctl = make(world, monkeypatch)
    ctl.recorder.deaf = True
    world.key_down = True
    ctl._hotkey_pressed()

    hold(ctl, world, held)
    release(ctl, world)

    assert words in card(ctl)[1] and ctl._runner.calls == []


def test_speech_that_cannot_be_understood_is_reported(world, monkeypatch):
    ctl = make(world, monkeypatch)
    monkeypatch.setattr(
        controller_module.voice,
        "transcribe_in_background",
        lambda _m, _pcm, _text, on_error: on_error("I did not catch that."),
    )

    hold_and_release(ctl, world)

    assert card(ctl) == ("Problem", "I did not catch that.") and ctl._runner.calls == []


def test_a_hold_too_short_to_be_speech_is_dropped(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.recorder.pcm = b"\x00\x00" * 100
    heard = []
    monkeypatch.setattr(controller_module.voice, "transcribe_in_background", lambda *a: heard.append(a))

    hold_and_release(ctl, world)

    assert heard == [] and not ctl.hud.isVisible()


@pytest.mark.parametrize("cause", ["model", "microphone"])
def test_voice_that_cannot_start_says_why(world, monkeypatch, cause):
    ctl = make(world, monkeypatch)
    if cause == "model":
        monkeypatch.setattr(controller_module.voice, "speech_problem", lambda _m: "The speech model is not downloaded.")
    else:
        ctl.recorder.fail = "The microphone could not be opened: no device"

    hold_and_release(ctl, world)

    assert card(ctl)[0] == "Problem" and not ctl.recorder.recording and not ctl._hotkey_timer.isActive()


def test_heard_words_are_sent_like_typed_ones(world, monkeypatch):
    ctl = make(world, monkeypatch)

    say(ctl, HEARD, "scroll down")

    assert ctl._runner.calls == [("submit", "scroll down")]


def test_a_shortcut_another_program_owns_is_explained(world, monkeypatch):
    world.hotkey_free = False
    ctl = make(world, monkeypatch)

    ctl._register_hotkey()

    assert "already uses Ctrl+Space" in card(ctl)[1]


def test_a_shortcut_that_makes_no_sense_is_explained(world, monkeypatch):
    ctl = make(world, monkeypatch, ACCEPTED.with_(hotkey="hyper+space"))

    ctl._register_hotkey()

    assert "is not valid" in card(ctl)[1]


# ------------------------------------------------------------------ starting, restarting, quitting
def wait_until(condition, seconds=5.0) -> bool:
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        QApplication.processEvents()  # deliver events queued from worker threads
        if condition():
            return True
        time.sleep(0.01)
    return False


def brains(monkeypatch, *, delay=0.0, fail=None):
    started = []

    def start(spec, log_dir):
        time.sleep(delay)
        if fail:
            raise brainproc.BrainError(fail)
        started.append(SimpleNamespace(spec=spec, port=5000 + len(started), url="ws://b", owner_token="t"))
        return started[-1]

    monkeypatch.setattr(controller_module.brainproc, "start", start)
    return started


def test_start_brings_up_a_brain_and_a_session_for_the_chosen_planner(world, monkeypatch):
    started = brains(monkeypatch)
    ctl = make(world, monkeypatch, WITH_CLAUDE, connected=False, real_restart=True)

    ctl.start("what is on my screen?")
    assert wait_until(lambda: ctl._runner is not None)
    say(ctl, events.CONNECTED, "fake:demo")

    assert started[0].spec.provider == "fake:demo" and ctl._brain is started[0]
    assert ctl._runner.cfg.mode == protocol.MODE_DRY_RUN and ctl._runner.cfg.drive_consent is False
    assert FakeClaude.made[0].task == "what is on my screen?"  # the request given at start is sent once ready


def test_speech_is_loaded_once_and_only_after_the_brain_is_up(world, monkeypatch):
    brains(monkeypatch)
    warmed = []
    ctl = make(world, monkeypatch, WITH_CLAUDE, connected=False, real_restart=True)
    monkeypatch.setattr(controller_module.voice, "warm", warmed.append)

    ctl.start()
    assert wait_until(lambda: ctl._runner is not None)
    before = list(warmed)
    say(ctl, events.CONNECTED, "fake:demo")
    say(ctl, events.CONNECTED, "fake:demo")  # after a restart from the tray

    assert before == [] and warmed == [WITH_CLAUDE.speech_model]


def test_speech_waits_for_the_end_of_a_request_that_was_there_first(world, monkeypatch):
    """Loading it holds up everything in Freefall, and during a task the user's mouse passes through here."""
    brains(monkeypatch)
    warmed = []
    ctl = make(world, monkeypatch, WITH_CLAUDE, connected=False, real_restart=True)
    monkeypatch.setattr(controller_module.voice, "warm", warmed.append)
    ctl.start()
    assert wait_until(lambda: ctl._runner is not None)

    ctl._first_request = "open notepad"
    say(ctl, events.CONNECTED, "fake:demo")
    during = ctl._busy, list(warmed)
    ctl._finish()

    assert during == (True, []) and warmed == [WITH_CLAUDE.speech_model]


def test_changing_mode_keeps_the_brain_and_replaces_the_session(world, monkeypatch):
    started = brains(monkeypatch)
    ctl = make(world, monkeypatch, ACCEPTED.with_(drive_consent=True), connected=False, real_restart=True)
    ctl._restart(new_brain=True)
    assert wait_until(lambda: ctl._runner is not None)
    first = ctl._runner

    ctl._choose_mode(protocol.MODE_DRIVE)

    assert wait_until(lambda: ctl._runner is not None and ctl._runner is not first)
    assert len(started) == 1 and ("close",) in first.calls and world.stopped_brains == []
    assert ctl._runner.cfg.mode == protocol.MODE_DRIVE and ctl._runner.cfg.drive_consent is True


def test_restarts_in_quick_succession_leave_one_brain_and_stop_the_rest(world, monkeypatch):
    started = brains(monkeypatch, delay=0.05)
    ctl = make(world, monkeypatch, connected=False, real_restart=True)

    for _ in range(4):
        ctl._restart(new_brain=True)
    assert wait_until(lambda: ctl._restarting.acquire(blocking=False) and ctl._brain is not None)
    ctl._restarting.release()
    time.sleep(0.2)

    assert ctl._brain is started[-1]
    assert world.stopped_brains == started[:-1]


def test_a_brain_that_will_not_start_is_reported(world, monkeypatch):
    brains(monkeypatch, fail="The Freefall brain stopped while starting.\nnot signed in")
    ctl = make(world, monkeypatch, connected=False, real_restart=True)

    ctl._restart(new_brain=True)

    assert wait_until(lambda: card(ctl)[0] == "Problem") and "not signed in" in card(ctl)[1]


def test_restarting_in_the_middle_of_a_task_clears_the_card(world, monkeypatch):
    brains(monkeypatch)
    ctl = make(world, monkeypatch, real_restart=True)
    ctl.submit("open notepad")

    ctl._restart(new_brain=False)

    assert not ctl._busy and not ctl.hud.isVisible()


def test_quit_stops_claude_code_the_session_and_the_brain_even_mid_start(world, monkeypatch):
    started = brains(monkeypatch, delay=0.2)
    ctl = make(world, monkeypatch, connected=False, real_restart=True)
    ctl._restart(new_brain=True)
    time.sleep(0.05)  # the brain is still starting

    ctl.quit()

    assert world.stopped_brains == started and len(started) == 1
    assert ("close",) in FakeRunner.made[-1].calls and world.quits == 1 and ctl._brain is None
    assert threading.active_count() >= 1


# ------------------------------------------------------------------ the pointer, the kept Claude, asking
def test_the_pointer_follows_the_steps_of_a_request_and_leaves_after_it(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("click the button")
    say(ctl, events.LABEL, "Working")

    say(ctl, events.POINTER, x=400.0, y=300.0)
    QTest.qWait(GLIDE_MS + 200)  # it glides there from where the mouse was
    shown = ctl.cursor.isVisible()
    say(ctl, events.LABEL, "Listening")

    assert (
        shown
        and ctl.cursor.tip == (400.0, 300.0)
        and world.pointed[-1] == (400 - REACH["parachute"].left, 300 - REACH["parachute"].above)
    )
    assert ctl.cursor._linger.isActive()  # it goes shortly after the task


def test_the_pointer_is_on_screen_for_the_whole_request_even_with_no_mouse_steps(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)

    ctl.submit("open google chrome")
    at_start = (ctl.cursor.isVisible(), ctl.cursor.tip, ctl.cursor.tag)
    say(ctl, events.ENGINE, "Looking at the screen")
    looking = ctl.cursor.tag
    say(ctl, events.COMMAND, "press ctrl+l", ok=True, dry_run=False)
    keys = ctl.cursor.tag
    say(ctl, events.COMMAND, 'type "movie tickets"', ok=True, dry_run=False)
    say(ctl, events.COMMAND, "wait 500", ok=True, dry_run=False)

    assert at_start == (True, (640, 480), "Thinking") and (looking, keys, ctl.cursor.tag) == (
        "Looking",
        "Ctrl+L",
        "Typing",
    )


def test_a_pointer_event_with_no_request_running_shows_nothing(world, monkeypatch):
    ctl = make(world, monkeypatch)

    say(ctl, events.POINTER, x=400.0, y=300.0)

    assert not ctl.cursor.isVisible()


def test_claude_code_is_started_ahead_once_the_user_agreed_to_it(world, monkeypatch):
    agreed = make(world, monkeypatch, WITH_CLAUDE)
    not_yet = make(world, monkeypatch, settings.Settings(planner=settings.PLANNER_CLAUDE))
    other_planner = make(world, monkeypatch)

    assert agreed._claude_host.warmed == [(4321, "sonnet")]
    assert not_yet._claude_host.warmed == [] and other_planner._claude_host.warmed == []


def test_a_claude_request_uses_the_kept_process_and_names_the_mode(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)

    ctl.submit("open notepad")

    assert FakeClaude.made[0].host is ctl._claude_host and FakeClaude.made[0].mode == protocol.MODE_DRY_RUN


def test_turning_asking_off_needs_a_yes_and_restarts_the_session(world, monkeypatch):
    ctl = make(world, monkeypatch)
    world.answers = [False, True]

    ctl._choose_confirmations(False)
    declined = (ctl.settings.confirmations, list(world.restarts))
    ctl._choose_confirmations(False)
    ctl._choose_confirmations(True)

    assert declined == (True, []) and world.restarts == [False, False] and ctl.settings.confirmations is True
    assert world.asked == ["Stop asking before risky steps"] * 2  # turning it back on asks nothing


def test_the_words_are_kept_only_when_the_transcript_is_on(world, monkeypatch):
    written = []
    keeper = logging.Handler()
    keeper.emit = lambda record: written.append(record.getMessage())
    monkeypatch.setattr(controller_module.transcript, "handlers", [keeper])
    monkeypatch.setattr(controller_module.transcript, "level", logging.INFO)
    quiet = make(world, monkeypatch)
    quiet.submit("open my bank")
    say(quiet, events.SAY, "Opened it.")
    kept_when_off = list(written)
    noted = make(world, monkeypatch, ACCEPTED.with_(transcript=True))
    noted.submit("open notepad")
    say(noted, events.COMMAND, "press win", ok=True, dry_run=True)
    say(noted, events.SAY, "Opened Notepad.")
    kept_when_on = list(written)

    assert kept_when_off == []
    assert kept_when_on == ["request open notepad", "command press win", "say Opened Notepad."]


def test_stopping_the_brain_also_ends_the_kept_claude_process(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)

    ctl._shut_down(stop_brain=False)
    kept = ctl._claude_host.discards
    ctl._brain = SimpleNamespace(port=4321)
    ctl._shut_down(stop_brain=True)

    assert kept == 0 and ctl._claude_host.discards == 1


# ------------------------------------------------------------------ always listening
LISTENING = ACCEPTED.with_(listening=True)


def overhear(ctl, monkeypatch, *texts):
    """Say each of `texts` near the open microphone, one after the other."""
    queue = list(texts)
    monkeypatch.setattr(
        controller_module.voice, "transcribe_in_background", lambda _m, _pcm, on_text, _err: on_text(queue.pop(0))
    )
    for _ in texts:
        ctl._on_listened(AUDIO, SPEECH)
        QApplication.processEvents()


def test_always_listening_opens_the_microphone_at_start_and_the_tray_switch_closes_it(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)

    ctl.start()
    at_start = ctl.listener.listening
    ctl.tray.listening_chosen.emit(False)

    assert at_start and not ctl.listener.listening and world.saved[-1].listening is False


def test_a_spoken_request_with_the_wake_word_is_sent_without_any_key(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad.")

    assert ctl._runner.calls == [("submit", "open notepad.")] and ctl._busy


def test_talk_that_is_not_for_freefall_does_nothing_and_is_not_logged(world, monkeypatch, caplog):
    ctl = make(world, monkeypatch, LISTENING.with_(transcript=True))

    with caplog.at_level(logging.INFO):
        overhear(ctl, monkeypatch, "did you see the game last night", "[INAUDIBLE]")

    assert ctl._runner.calls == [] and not ctl.hud.isVisible() and "game" not in caplog.text


def submitted(ctl) -> list[str]:
    return [call[1] for call in ctl._runner.calls if call[0] == "submit"]


def test_the_wake_word_alone_waits_for_the_request_that_follows_however_long_that_takes(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()
    ctl._runner, ctl._brain, ctl._ready = FakeRunner(), SimpleNamespace(port=4321, url="ws://x", owner_token="t"), True

    overhear(ctl, monkeypatch, "Freefall.")
    waiting = ctl.pill.label.text()
    world.now += 3600
    overhear(ctl, monkeypatch, "open notepad")

    assert waiting == 'On. Say "goodbye" to end' and submitted(ctl) == ["open notepad"]


def test_once_woken_every_request_needs_no_wake_word_until_goodbye(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    world.now += 600
    overhear(ctl, monkeypatch, "now type hello in it")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    overhear(ctl, monkeypatch, "Freefall, goodbye.", "and close it")

    assert submitted(ctl) == ["open notepad", "now type hello in it"] and not ctl._awake


def test_stop_only_stops_the_task_with_or_without_the_name_and_turn_off_ends_it_all(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, tidy my desktop", "stop", "Free fall stop")
    after_stops = ctl._awake, ctl._runner.calls.count(("stop_task",))
    overhear(ctl, monkeypatch, "turn off")

    assert after_stops == (True, 2) and not ctl._awake and ctl._runner.calls.count(("stop_task",)) == 3


@pytest.mark.parametrize(
    "farewell", ["goodbye", "Goodbye.", "Freefall, goodbye", "bye Freefall", "just turn off", "be quiet"]
)
def test_saying_goodbye_ends_the_conversation(world, monkeypatch, farewell):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall", farewell, "open notepad")

    assert submitted(ctl) == [] and not ctl._awake


def test_with_nothing_running_stop_does_nothing_and_the_conversation_goes_on(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall", "stop", "Freefall, stop", "open notepad")

    assert submitted(ctl) == ["open notepad"] and ctl._runner.calls == [("submit", "open notepad")]


def test_a_request_that_only_mentions_turning_something_off_is_a_request(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall", "turn off the bluetooth")

    assert submitted(ctl) == ["turn off the bluetooth"] and ctl._awake


def test_goodbye_from_someone_who_never_woke_it_is_just_talk(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "okay goodbye", "bye")

    assert not ctl._awake and ctl._runner.calls == []


def test_a_cough_the_speech_model_wrote_down_as_words_is_no_request(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall", "Thank you.", "you", "[MUSIC]", "Okay.")

    assert submitted(ctl) == [] and ctl._awake


def end_task(ctl, answer="Done.") -> None:
    """The running request ends, as its planner reports it."""
    if ctl._claude is None:
        say(ctl, events.TASK, "task", state="active")
        say(ctl, events.SAY, answer)
        say(ctl, events.LABEL, "Listening")
        return
    say(ctl, events.SAY, answer)
    ctl._claude.running = False
    say(ctl, events.LABEL, "Idle", source=controller_module.SOURCE_CLAUDE)


def test_with_the_chatgpt_planner_what_is_said_meanwhile_waits_and_runs_in_order(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "open paint", "then open the calculator")
    shown, before_the_end = ctl.hud.step.text(), submitted(ctl)
    end_task(ctl, "Notepad is open.")
    QApplication.processEvents()
    answer_can_be_read = card(ctl)[1], submitted(ctl)
    later(ctl)
    second = submitted(ctl)
    end_task(ctl)
    later(ctl)

    assert "2 waiting" in shown and before_the_end == ["open notepad"]
    assert answer_can_be_read == ("Notepad is open.", ["open notepad"])
    assert second == ["open notepad", "open paint"]
    assert submitted(ctl) == ["open notepad", "open paint", "then open the calculator"]


def later(ctl) -> None:
    """The moment for reading the answer is over: let what waits have its turn."""
    due, HandTimer.due = HandTimer.due, []
    for after_ms, start in due:
        assert after_ms == speech_control.NEXT_AFTER_S * 1000
        start()
    QApplication.processEvents()


def test_what_waited_is_dropped_when_the_session_is_replaced(world, monkeypatch):
    brains(monkeypatch)
    ctl = make(world, monkeypatch, LISTENING, real_restart=True)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "delete the old files")
    waiting = ctl._meanwhile.waiting
    ctl._restart(new_brain=False)  # the mode was changed in the tray

    assert waiting == ["delete the old files"] and ctl._meanwhile.waiting == []


def test_what_waited_is_not_sent_to_a_later_session_or_over_a_disconnect(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "delete the old files")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    ctl._generation += 1  # a restart, before the wait was over
    later(ctl)
    sent_to_the_new_session = submitted(ctl)[1:]
    ctl._on_event(ctl._generation, UiEvent(events.CONNECTED, "fake:demo", {}))
    overhear(ctl, monkeypatch, "open notepad again", "and delete the old files")
    ctl._on_event(ctl._generation, UiEvent(events.CLOSED, "The brain went away.", {}))
    later(ctl)

    assert sent_to_the_new_session == [] and submitted(ctl) == ["open notepad", "open notepad again"]
    assert "disconnected" in card(ctl)[1]


def test_something_said_just_before_the_next_one_starts_does_not_push_it_out(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "open paint")
    end_task(ctl)
    overhear(ctl, monkeypatch, "and open the calculator")

    assert submitted(ctl) == ["open notepad", "open paint"] and ctl._meanwhile.waiting == ["and open the calculator"]


def test_the_wake_word_said_while_a_request_runs_starts_the_conversation_too(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)
    ctl.submit("tidy my desktop")

    overhear(ctl, monkeypatch, "Freefall, also open notepad")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    overhear(ctl, monkeypatch, "never mind that, open paint")

    assert ctl._awake and submitted(ctl) == ["tidy my desktop", "also open notepad"]
    assert ctl._meanwhile.waiting == ["never mind that, open paint"]


def test_a_microphone_that_is_opened_again_keeps_the_conversation_going(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()
    ctl._runner, ctl._brain, ctl._ready = FakeRunner(), SimpleNamespace(port=4321, url="ws://x", owner_token="t"), True
    overhear(ctl, monkeypatch, "Freefall")

    ctl.listener.stalled = True
    ctl._check_listener()
    overhear(ctl, monkeypatch, "open notepad")

    assert submitted(ctl) == ["open notepad"]


def test_a_stop_drops_what_was_waiting_to_go_next(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "make it bigger", "stop")
    say(ctl, events.STOPPED, "Stopped.")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    later(ctl)

    assert submitted(ctl) == ["open notepad"] and ctl._meanwhile.waiting == []


def test_when_a_request_ends_the_mouse_pointer_goes_back_to_the_user(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.submit("open notepad")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)

    assert ctl._runner.returned_pointer == 1 and not ctl._busy


def test_saying_stop_while_it_works_stops_it_and_other_talk_does_not(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)
    ctl.submit("tidy my desktop")

    overhear(ctl, monkeypatch, "Freefall, also open notepad", "that looks wrong")
    carried_on = ("stop_task",) not in ctl._runner.calls
    overhear(ctl, monkeypatch, "Stop.")

    assert carried_on and ctl._runner.calls.count(("stop_task",)) == 1
    assert [c for c in ctl._runner.calls if c[0] == "submit"] == [("submit", "tidy my desktop")]


def test_with_the_switch_off_nothing_overheard_is_even_transcribed(world, monkeypatch):
    ctl = make(world, monkeypatch)
    transcribed = []
    monkeypatch.setattr(controller_module.voice, "transcribe_in_background", lambda *a: transcribed.append(a))

    ctl._on_listened(AUDIO, SPEECH)

    assert transcribed == []


def test_things_said_become_text_one_at_a_time_and_a_cough_does_not_push_out_a_stop(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)
    jobs = []
    monkeypatch.setattr(
        controller_module.voice, "transcribe_in_background", lambda _m, pcm, on_text, _err: jobs.append((pcm, on_text))
    )

    ctl.submit("tidy my desktop")
    for pcm in (b"talk", b"stop", b"cough"):
        ctl._on_listened(AUDIO, pcm)
    at_once = len(jobs)
    for heard in ("nothing for you", "Freefall, stop", "you"):
        jobs[-1][1](heard)
        QApplication.processEvents()

    assert at_once == 1 and [pcm for pcm, _ in jobs] == [b"talk", b"stop", b"cough"]
    assert ctl._runner.calls.count(("stop_task",)) == 1


def test_push_to_talk_keeps_always_listening_from_hearing_the_same_words(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)
    monkeypatch.setattr(controller_module.voice, "transcribe_in_background", lambda *_a: None)

    ctl._start_talking()
    while_held = ctl.listener.paused
    ctl._finish_talking()

    assert while_held and not ctl.listener.paused


@pytest.mark.parametrize("cause", ["model", "microphone"])
def test_always_listening_that_cannot_start_says_why(world, monkeypatch, cause):
    if cause == "model":
        monkeypatch.setattr(controller_module.voice, "speech_problem", lambda _m: "The speech model is not downloaded.")
    ctl = make(world, monkeypatch, LISTENING)
    ctl.listener.fail = "The microphone could not be opened: busy"

    ctl._set_listening()

    assert card(ctl)[0] == "Problem" and "Always listening is off" in card(ctl)[1]
    assert not ctl.listener.listening and not ctl.tray.listening_action.isChecked()


def test_quitting_closes_the_microphone(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()

    ctl.quit()

    assert not ctl.listener.listening


def test_switching_listening_off_and_on_mid_sentence_does_not_leave_it_deaf(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)
    jobs = []
    monkeypatch.setattr(
        controller_module.voice, "transcribe_in_background", lambda _m, pcm, on_text, _err: jobs.append((pcm, on_text))
    )

    ctl._on_listened(AUDIO, b"first")
    ctl.tray.listening_chosen.emit(False)
    jobs[0][1]("Freefall, open notepad")  # arrives after the switch went off: not acted on
    QApplication.processEvents()
    ctl.tray.listening_chosen.emit(True)
    ctl._on_listened(AUDIO, b"second")

    assert [pcm for pcm, _ in jobs] == [b"first", b"second"] and ctl._runner.calls == []


def test_without_a_wake_word_everything_is_a_request_in_watch_mode_but_not_in_act_mode(world, monkeypatch):
    watching = make(world, monkeypatch, LISTENING.with_(wake_word=""))
    overhear(watching, monkeypatch, "open notepad")
    acting = make(world, monkeypatch, LISTENING.with_(wake_word="", mode=protocol.MODE_DRIVE, drive_consent=True))
    overhear(acting, monkeypatch, "open notepad")

    assert watching._runner.calls == [("submit", "open notepad")] and acting._runner.calls == []


def test_a_spoken_request_is_noted_in_the_log_as_spoken_without_its_words(world, monkeypatch, caplog):
    ctl = make(world, monkeypatch, LISTENING)

    with caplog.at_level(logging.INFO, logger="freefall_win"):
        overhear(ctl, monkeypatch, "Freefall, open my diary")

    assert "voice request (13 chars)" in caplog.text and "diary" not in caplog.text


def test_a_spoken_request_never_opens_the_first_request_question(world, monkeypatch):
    ctl = make(world, monkeypatch, settings.Settings(listening=True))  # no planner agreed to yet

    overhear(ctl, monkeypatch, "Freefall, open notepad")

    assert world.asked == [] and ctl._runner.calls == [] and card(ctl)[0] == "Heard you"


def test_a_microphone_that_went_dead_is_opened_again(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()

    ctl._check_listener()  # still delivering sound: left alone
    ctl.listener.stalled = True
    ctl._check_listener()

    assert ctl.listener.starts == 2 and ctl.listener.listening and ctl._listener_check.isActive()


def test_a_second_request_that_arrives_during_the_first_request_question_is_not_sent_twice(world, monkeypatch):
    ctl = make(world, monkeypatch, settings.Settings())

    def answer_while_another_request_starts(_self, title, _question):
        world.asked.append(title)
        if len(world.asked) == 1:
            ctl.submit("open notepad")  # the same request again, while the question is still up
        return True

    monkeypatch.setattr(Controller, "_ask", answer_while_another_request_starts)

    ctl.submit("open notepad")

    assert [c for c in ctl._runner.calls if c[0] == "submit"] == [("submit", "open notepad")]


def test_a_near_miss_of_the_wake_word_is_noted_in_the_log_without_its_words(world, monkeypatch, caplog):
    ctl = make(world, monkeypatch, LISTENING)

    with caplog.at_level(logging.INFO, logger="freefall_win"):
        overhear(ctl, monkeypatch, "Free for open my diary", "what a lovely evening")

    assert caplog.text.count("close to the wake word") == 1 and "diary" not in caplog.text
    assert ctl._runner.calls == []


def test_with_the_transcript_on_each_thing_overheard_leaves_numbers_but_never_its_words(world, monkeypatch, caplog):
    ctl = make(world, monkeypatch, LISTENING.with_(transcript=True))
    ctl.listener.loudest = 900.0

    with caplog.at_level(logging.INFO):
        overhear(ctl, monkeypatch, "what a lovely evening")
        ctl._check_listener()

    assert "overheard 1.0 s, 21 chars, wake word match" in caplog.text and "lovely" not in caplog.text
    assert "microphone: loudest sound 900" in caplog.text


def test_with_the_transcript_off_nothing_about_what_was_overheard_is_written(world, monkeypatch, caplog):
    ctl = make(world, monkeypatch, LISTENING)
    ctl.listener.loudest = 900.0

    with caplog.at_level(logging.INFO):
        overhear(ctl, monkeypatch, "what a lovely evening")
        ctl._check_listener()

    assert "overheard" not in caplog.text and "microphone" not in caplog.text


# ------------------------------------------------------------------ the listening pill
def test_while_always_listening_a_pill_is_on_screen_and_makes_way_for_a_task(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()
    ctl._runner, ctl._brain, ctl._ready = FakeRunner(), SimpleNamespace(port=4321, url="ws://x", owner_token="t"), True
    waiting = ctl.pill.isVisible(), ctl.pill.label.text()

    ctl.submit("open notepad")
    ctl._sync_pill()
    during_task = ctl.pill.isVisible()
    ctl.tray.listening_chosen.emit(False)

    assert waiting == (True, 'Listening for "Freefall"') and not during_task
    assert not ctl.pill.isVisible() and not ctl._pill_timer.isActive()


def test_the_pill_shows_that_it_hears_you_and_says_when_that_was_not_for_freefall(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()
    jobs = []
    monkeypatch.setattr(
        controller_module.voice, "transcribe_in_background", lambda _m, _pcm, on_text, _err: jobs.append(on_text)
    )

    ctl._on_listened(AUDIO, SPEECH)
    ctl._sync_pill()
    hearing = ctl.pill.label.text()
    jobs[0]("what a lovely evening")
    QApplication.processEvents()
    ctl._sync_pill()
    missed = ctl.pill.label.text()
    ctl._on_listened(AUDIO, SPEECH)
    jobs[1]("free for")
    QApplication.processEvents()
    ctl._sync_pill()
    missed_again = ctl.pill.label.text()
    world.now += 10
    ctl._sync_pill()

    assert hearing == "Hearing you ..." and missed == 'Heard "what a lovely evening"'
    assert missed_again == 'Heard "free for"'
    assert ctl.pill.label.text() == 'Listening for "Freefall"'


def test_the_speech_model_is_told_the_wake_word_before_each_thing_heard(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    order = []
    monkeypatch.setattr(controller_module.voice, "expect", lambda name: order.append(name))
    monkeypatch.setattr(controller_module.voice, "transcribe_in_background", lambda *_a: order.append("transcribe"))

    ctl._transcribe_overheard(SPEECH)

    assert order == ["freefall", "transcribe"]


def test_noise_that_holds_no_words_does_not_make_the_pill_say_it_heard_you(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()

    overhear(ctl, monkeypatch, "[INAUDIBLE]")
    ctl._sync_pill()

    assert ctl.pill.label.text() == 'Listening for "Freefall"'


def test_the_pill_is_not_up_while_the_prompt_bar_is_open_and_goes_when_freefall_quits(world, monkeypatch, screen):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    ctl.start()

    ctl.prompt.open(screen)
    ctl._sync_pill()
    behind_the_bar = ctl.pill.isVisible()
    ctl.prompt.close_bar()
    ctl._sync_pill()
    back = ctl.pill.isVisible()
    ctl.quit()

    assert not behind_the_bar and back and not ctl.pill.isVisible()


# ------------------------------------------------------------------ which screen
class FakeScreen:
    def __init__(self, x, y, w=1920, h=1080):
        from PySide6.QtCore import QRect

        self.rect = QRect(x, y, w, h)

    def availableGeometry(self):
        return self.rect


def two_screens(monkeypatch, mouse_on):
    main, side = FakeScreen(0, 0), FakeScreen(-1920, 136)
    gui = controller_module.QGuiApplication
    monkeypatch.setattr(gui, "screens", staticmethod(lambda: [main, side]))
    monkeypatch.setattr(gui, "primaryScreen", staticmethod(lambda: main))
    monkeypatch.setattr(
        gui, "screenAt", staticmethod(lambda p: next((s for s in (main, side) if s.rect.contains(p)), None))
    )
    monkeypatch.setattr(screens.QCursor, "pos", staticmethod(lambda: mouse_on.rect.center()))
    return main, side


def test_the_bar_opens_on_the_screen_with_the_window_you_are_typing_in_not_where_the_mouse_rests(world, monkeypatch):
    ctl = make(world, monkeypatch, ACCEPTED.with_(display=settings.DISPLAY_ALL))
    main, side = two_screens(monkeypatch, mouse_on=FakeScreen(-1920, 136))
    monkeypatch.setattr(controller_module.desk, "foreground_window", lambda: 77)
    monkeypatch.setattr(controller_module.desk, "window_centre", lambda hwnd: (900, 500) if hwnd == 77 else None)

    with_a_window = ctl._screen_rect()
    monkeypatch.setattr(controller_module.desk, "foreground_window", lambda: 0)  # nothing in front: go by the mouse
    without = ctl._screen_rect()

    assert with_a_window == main.rect and without == side.rect


def test_a_fixed_display_keeps_the_bar_on_that_display(world, monkeypatch):
    ctl = make(world, monkeypatch, ACCEPTED.with_(display=2))
    _, side = two_screens(monkeypatch, mouse_on=FakeScreen(0, 0))

    assert ctl._screen_rect() == side.rect


def test_the_listening_pill_is_on_every_screen(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING, connected=False)
    main, _side = two_screens(monkeypatch, mouse_on=FakeScreen(0, 0))

    ctl.start()
    tops = sorted(pill.y() + pill.panel.y() for pill in ctl._pills.all)
    monkeypatch.setattr(controller_module.QGuiApplication, "screens", staticmethod(lambda: [main]))  # one unplugged
    ctl._sync_pill()

    assert len(ctl._pills.all) == 2 and all(pill.label.text().startswith("Listening") for pill in ctl._pills.all)
    assert tops == [0, 136] and [pill.isVisible() for pill in ctl._pills.all] == [True, False]
    ctl.quit()
    assert not any(pill.isVisible() for pill in ctl._pills.all)


def test_each_use_of_the_shortcut_is_noted_in_the_log(world, monkeypatch, caplog):
    ctl = make(world, monkeypatch)

    with caplog.at_level(logging.INFO, logger="freefall_win"):
        ctl._hotkey_pressed()
        ctl._poll_hotkey()
        ctl._hotkey_pressed()
        ctl._poll_hotkey()

    assert "shortcut: tap, opens the bar" in caplog.text and "shortcut: tap, closes the bar" in caplog.text


@pytest.mark.parametrize("call_off", ["stop", "goodbye", "Freefall, stop", "turn off"])
def test_what_waited_can_still_be_called_off_in_the_moment_before_it_starts(world, monkeypatch, call_off):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "close all tabs")
    say(ctl, events.SAY, "Notepad is open.")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    QApplication.processEvents()
    about_to_go = ctl._spoken_due
    overhear(ctl, monkeypatch, call_off)
    later(ctl)

    assert about_to_go == "close all tabs" and submitted(ctl) == ["open notepad"]
    assert ctl._spoken_due == "" and ctl._meanwhile.waiting == []


@pytest.mark.parametrize("call_off", ["escape", "tray", "shortcut"])
def test_every_way_to_stop_also_calls_off_what_was_about_to_start(world, monkeypatch, call_off):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "close all tabs")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    about_to_go = ctl._spoken_due
    if call_off == "escape":
        say(ctl, events.STOPPED, "Stopped: Esc twice.")
    elif call_off == "tray":
        ctl.stop()
    else:
        ctl._hotkey_pressed()
        ctl._poll_hotkey()
    later(ctl)

    assert about_to_go == "close all tabs" and submitted(ctl) == ["open notepad"]


def test_a_stop_lets_go_of_the_keyboard_before_it_ends_claude_code(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("open notepad")
    order = []
    monkeypatch.setattr(ctl._claude, "stop", lambda: order.append("claude"))
    monkeypatch.setattr(ctl._runner, "stop_task", lambda: order.append("input"))

    ctl.stop()

    assert order == ["input", "claude"]


def test_a_question_stays_up_while_the_user_does_something_else(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("send the mail")

    say(ctl, events.CONFIRM, "press return", confirm_id="q1", countdown_s=60)
    say(ctl, events.PAUSED, "Waiting for you to finish.")
    say(ctl, events.RESUMED)

    assert ctl.hud.asking


def test_a_request_that_cannot_see_the_screen_ends_and_says_so(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("open notepad")

    say(ctl, events.STOPPED, "Freefall cannot see the screen right now.")
    say(ctl, events.ERROR, "Freefall cannot see the screen right now.", code="screen")
    say(ctl, events.STOPPED, "Stopped.", source=controller_module.SOURCE_CLAUDE)
    say(ctl, events.LABEL, "Idle", source=controller_module.SOURCE_CLAUDE)

    assert not ctl._busy and "cannot see the screen" in card(ctl)[1]


def test_what_waited_is_sent_once_when_nothing_calls_it_off(world, monkeypatch):
    ctl = make(world, monkeypatch, LISTENING)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "close all tabs")
    say(ctl, events.SAY, "Notepad is open.")
    say(ctl, events.LABEL, "Listening", source=controller_module.SOURCE_CLAUDE)
    later(ctl)
    later(ctl)

    assert submitted(ctl) == ["open notepad", "close all tabs"] and ctl._spoken_due == ""


# ------------------------------------------------------------------ said while Claude Code works: it decides
TALKING_TO_CLAUDE = WITH_CLAUDE.with_(listening=True)


def decided(ctl, what, number) -> None:
    say(ctl, events.TAKEN_IN, number=number)
    say(ctl, events.DECIDED, what, number=number)


def step_lines(ctl, monkeypatch) -> list[str]:
    """Every line the card is given to show, in full: what it draws is cut to the width of the font here."""
    lines = []
    monkeypatch.setattr(ctl.hud, "show_step", lines.append)
    return lines


def tasks() -> list[str]:
    return [claude.task for claude in FakeClaude.made]


def test_what_is_said_meanwhile_goes_to_claude_and_no_older_step_runs_until_it_was_read(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, draw a house", "make the roof red", "and add a door")
    heard = ctl.hud.step.text()
    say(ctl, events.TAKEN_IN, number=1)
    after_one = list(ctl._runner.calls)
    say(ctl, events.TAKEN_IN, number=2)

    assert FakeClaude.made[0].told == [(1, "make the roof red"), (2, "and add a door")]
    assert heard == "heard: and add a door" and ctl._meanwhile.waiting == []
    assert after_one == [("prepare",), ("hold_steps", True), ("hold_steps", True)]  # one was still unread
    assert ctl._runner.calls[-1] == ("hold_steps", False)


def test_a_change_stays_in_the_task_and_another_job_runs_after_it(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)
    lines = step_lines(ctl, monkeypatch)

    overhear(ctl, monkeypatch, "Freefall, draw a house", "make the roof red", "look up flights to Montreal")
    decided(ctl, "now", 1)
    decided(ctl, "next", 2)
    before_the_end = tasks()
    end_task(ctl, "The house has a red roof.")
    answer = card(ctl)[1]
    later(ctl)

    assert lines[-3:-1] == ["changing: make the roof red", "next: look up flights to Montreal"]
    assert before_the_end == ["draw a house"] and answer == "The house has a red roof."
    assert tasks() == ["draw a house", "look up flights to Montreal"]


def test_a_waiting_request_can_be_called_off_and_talk_for_others_is_left_out(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)
    lines = step_lines(ctl, monkeypatch)

    overhear(
        ctl, monkeypatch, "Freefall, draw a cat", "then open notepad", "never mind the notepad", "I told her at seven"
    )
    decided(ctl, "next", 1)
    decided(ctl, "now", 2)
    say(ctl, events.DECIDED, "drop", number=1)
    decided(ctl, "drop", 3)

    assert lines[-2:] == ["called off: then open notepad", "left out: I told her at seven"]
    assert ctl._meanwhile.waiting == []


def test_something_claude_never_took_in_waits_instead_of_getting_lost(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, draw a cat", "open notepad")
    FakeClaude.made[0].takes_more = False  # its answer is already on the way
    overhear(ctl, monkeypatch, "and open paint")
    end_task(ctl)
    later(ctl)

    assert tasks() == ["draw a cat", "open notepad"] and ctl._meanwhile.waiting == ["and open paint"]


def test_stop_ends_the_task_and_empties_the_queue(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, draw a cat", "then open notepad")
    decided(ctl, "next", 1)
    overhear(ctl, monkeypatch, "stop")
    say(ctl, events.STOPPED, "Stopped.")
    say(ctl, events.LABEL, "Idle", source=controller_module.SOURCE_CLAUDE)
    later(ctl)

    assert tasks() == ["draw a cat"] and ctl._meanwhile.waiting == [] and FakeClaude.made[0].stops >= 1


def test_the_next_task_and_what_was_said_right_before_it_go_to_claude_together(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, open notepad", "then close all tabs")
    decided(ctl, "next", 1)
    end_task(ctl)
    overhear(ctl, monkeypatch, "only the ones about cars")

    assert tasks() == ["open notepad", "then close all tabs"]
    assert FakeClaude.made[1].told == [(2, "only the ones about cars")]
    assert ctl._runner.calls[-2:] == [("prepare",), ("hold_steps", True)]


def test_what_is_said_does_not_cover_a_question_from_the_safety_check(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, send the mail")
    say(ctl, events.CONFIRM, "press return", confirm_id="q1", countdown_s=60)
    overhear(ctl, monkeypatch, "and open notepad")

    assert ctl.hud.asking and FakeClaude.made[0].told == [(1, "and open notepad")]


@pytest.mark.parametrize(
    ("words", "told", "stops"), [("make it blue", [(1, "make it blue")], 0), ("stop", [], 1), ("", [], 0)]
)
def test_holding_the_shortcut_while_claude_works_talks_to_the_task(world, monkeypatch, words, told, stops):
    ctl = make(world, monkeypatch, WITH_CLAUDE)

    def transcribe(_model, _pcm, on_text, on_error):
        on_text(words) if words else on_error("No speech was heard.")

    monkeypatch.setattr(controller_module.voice, "transcribe_in_background", transcribe)
    ctl.submit("draw a house")

    early, listening = hold_and_release(ctl, world)
    QApplication.processEvents()

    assert not early and listening == (True, "Listening")
    assert FakeClaude.made[0].told == told and FakeClaude.made[0].stops == stops
    assert ctl._busy and ctl._problem == "" and ctl.hud.state.text() == "Working"


def test_with_the_chatgpt_planner_holding_the_shortcut_still_stops_the_task(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.submit("draw a house")

    _, listening = hold_and_release(ctl, world)

    assert listening[0] is False and ("stop_task",) in ctl._runner.calls


def test_a_request_put_off_while_holding_the_shortcut_runs_without_always_listening(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    monkeypatch.setattr(
        controller_module.voice,
        "transcribe_in_background",
        lambda _m, _pcm, on_text, _err: on_text("then open notepad"),
    )

    ctl.submit("draw a house")
    hold_and_release(ctl, world)
    QApplication.processEvents()
    decided(ctl, "next", 1)
    end_task(ctl)
    later(ctl)

    assert tasks() == ["draw a house", "then open notepad"]


# ------------------------------------------------------------------ the shortcut held while a task runs or ends
@pytest.fixture
def talk(world, monkeypatch):
    """Hold the shortcut; `during` happens while you talk and `after` before the words are ready."""

    def held(ctl, words="", *, during=lambda: None, after=lambda: None):
        ready = []
        monkeypatch.setattr(
            speech_control.voice,
            "transcribe_in_background",
            lambda _m, _pcm, on_text, on_error: ready.append(
                lambda: on_text(words) if words else on_error("No speech.")
            ),
        )
        world.key_down = True
        ctl._hotkey_pressed()
        hold(ctl, world)
        during()
        QApplication.processEvents()
        world.key_down = False
        ctl._poll_hotkey()
        after()
        QApplication.processEvents()
        for words_are_ready in ready:
            words_are_ready()
        QApplication.processEvents()

    return held


def test_the_next_request_does_not_start_while_you_are_talking(world, monkeypatch, talk):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("draw a house")
    ctl._said_meanwhile("open notepad")
    decided(ctl, "next", 1)
    during = []

    def the_task_ends():
        end_task(ctl, "The house is done.")
        later(ctl)
        during.append((card(ctl)[0], tasks()))

    talk(ctl, "not that one, leave it", during=the_task_ends)

    assert during == [("Listening", ["draw a house"])]  # no "Done" over an open microphone
    assert tasks() == ["draw a house", "open notepad"]
    assert FakeClaude.made[1].told == [(2, "not that one, leave it")]  # it decides, before it does anything


@pytest.mark.parametrize("words", ["stop", "Freefall, stop.", "goodbye Freefall"])
def test_stop_said_into_the_shortcut_as_the_task_ends_calls_off_what_waits(world, monkeypatch, talk, words):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("draw a house")
    ctl._said_meanwhile("open notepad")
    decided(ctl, "next", 1)

    talk(ctl, words, after=lambda: end_task(ctl, "The house is done."))
    later(ctl)

    assert tasks() == ["draw a house"] and not ctl._busy
    assert card(ctl)[:2] == ("Done", "The house is done.")


@pytest.mark.parametrize("words", ["Freefall, stop", "goodbye"])
def test_stop_with_the_name_said_into_the_shortcut_stops_the_task(world, monkeypatch, talk, words):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("draw a house")

    talk(ctl, words)

    assert FakeClaude.made[0].stops == 1 and FakeClaude.made[0].told == []


def test_the_answer_and_the_next_request_come_after_a_talk_that_came_to_nothing(world, monkeypatch, talk):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("draw a house")
    ctl._said_meanwhile("open notepad")
    decided(ctl, "next", 1)

    talk(ctl, "", during=lambda: end_task(ctl, "The house is done."))
    answer = card(ctl)[:2]
    later(ctl)

    assert answer == ("Done", "The house is done.") and tasks() == ["draw a house", "open notepad"]


def test_a_question_that_comes_up_while_you_talk_stays_until_you_answer_it(world, monkeypatch, talk):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    ctl.submit("send the mail")

    talk(
        ctl,
        "and open notepad",
        during=lambda: say(ctl, events.CONFIRM, "press return", confirm_id="q1", countdown_s=60),
    )
    asked = ctl.hud.asking
    talk(ctl, "yes")  # held while the question is up: neither talks nor stops

    assert asked and ctl.hud.asking and FakeClaude.made[0].stops == 0
    assert FakeClaude.made[0].told == [(1, "and open notepad")]
    assert not [call for call in ctl._runner.calls if call[0] == "confirm"]


def test_what_is_said_after_a_stop_runs_once_claude_has_ended(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, draw a house", "then open paint", "stop")
    say(ctl, events.STOPPED, "Stopped.")
    FakeClaude.made[0].running, FakeClaude.made[0].takes_more = True, False  # it takes a moment to end
    overhear(ctl, monkeypatch, "open notepad")
    FakeClaude.made[0].running = False
    say(ctl, events.STOPPED, "Stopped.", source=controller_module.SOURCE_CLAUDE)
    say(ctl, events.LABEL, "Idle", source=controller_module.SOURCE_CLAUDE)
    later(ctl)

    assert tasks() == ["draw a house", "open notepad"]


def test_a_microphone_that_is_opened_again_keeps_what_waits(world, monkeypatch):
    ctl = make(world, monkeypatch, TALKING_TO_CLAUDE)

    overhear(ctl, monkeypatch, "Freefall, draw a house", "then open notepad")
    decided(ctl, "next", 1)
    ctl.listener.stalled = True
    ctl._check_listener()
    kept, starts = ctl._meanwhile.waiting, ctl.listener.starts
    ctl._apply(ctl.settings.with_(listening=False))

    assert starts == 1 and kept == ["then open notepad"] and ctl._meanwhile.waiting == []


# ------------------------------------------------------------------ updates
def test_freefall_is_only_idle_when_nothing_is_running_said_asked_or_shown(world, monkeypatch):
    ctl = make(world, monkeypatch, WITH_CLAUDE)
    idle = ctl.updater.idle
    at_rest = idle()
    ctl._awake = True
    in_conversation = idle()
    ctl._awake = False
    ctl._spoken_due = "open notepad"
    about_to_start = idle()
    ctl._spoken_due = ""
    ctl.recorder.recording = True
    talking = idle()
    ctl.recorder.recording = False
    ctl.open_prompt()
    typing = idle()
    ctl.prompt.close_bar()
    ctl.submit("open notepad")
    working = idle()
    ctl._claude.running = False
    say(ctl, events.LABEL, "Idle", source=CLAUDE)
    reading = idle()
    ctl.hud.hide()

    assert at_rest and idle()
    assert not any((in_conversation, about_to_start, talking, typing, working, reading))


def test_the_tray_switches_updates_and_the_updater_closes_freefall(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl._show_settings()

    ctl.tray.auto_update_action.trigger()
    ctl.tray.update_action.trigger()
    ctl.updater.offered.emit("9.0.0")
    ctl.updater.leaving.emit()

    assert ctl.updater.automatic is False and world.saved[-1].auto_update is False and world.restarts == []
    assert ctl.updater.asks == 1 and ctl.tray.update_action.text() == "Update to 9.0.0"
    assert world.quits == 1 and ctl.updater.stopped


def test_news_about_an_update_does_not_take_the_card_from_a_task(world, monkeypatch):
    ctl = make(world, monkeypatch)
    ctl.updater.said.emit("Updated", "Freefall is now version 9.0.0.", "done")
    at_rest = card(ctl)
    ctl.submit("open notepad")
    ctl.updater.said.emit("Update", "Getting version 9.0.1.", "idle")

    assert at_rest == ("Updated", "Freefall is now version 9.0.0.")
    assert card(ctl)[0] == "Thinking" and ctl.hud.step.text().startswith("Getting version")
