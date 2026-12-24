"""What becomes of what is said into the phone, and what the phone gets to see. The way to it is a stand-in."""

import pytest
from test_controller import ACCEPTED, SPEECH, WITH_CLAUDE, FakeClaude, make, say, world  # noqa: F401 - a fixture

from freefall_win import events, phone_control, settings
from freefall_win.phone_link import OPEN, PROBLEM, LinkState
from freefall_win.phone_server import ANSWER, SOUND, STOP, TALKING

WITH_PHONE = ACCEPTED.with_(phone=True)


class FakeLink:
    def __init__(self, board, on_call, on_state):
        self.board, self.on_call, self.on_state = board, on_call, on_state
        self.done, self.phone_is_here = [], False

    def open(self, port):
        self.done.append(("open", port))

    def shut(self):
        self.done.append("shut")

    def close(self):
        self.done.append("close")


@pytest.fixture
def phone(world, monkeypatch):  # noqa: F811
    """Makes a controller whose speech becomes text when the test says so: `phone(...).texts.pop(0)("open notepad")`."""
    monkeypatch.setattr(phone_control, "PhoneLink", FakeLink)
    waiting = []
    monkeypatch.setattr(
        phone_control.voice, "transcribe_in_background", lambda _model, pcm, text, _error: waiting.append((pcm, text))
    )

    def made(current=WITH_PHONE, **options):
        ctl = make(world, monkeypatch, current, **options)
        ctl.texts = waiting
        return ctl

    return made


def heard(ctl, text):
    ctl.texts.pop(0)[1](text)


def on_phone(ctl) -> dict:
    return ctl.board.read(0, 0)["card"]


def test_what_is_said_into_the_phone_is_done_here(phone):
    ctl = phone()

    ctl.phoned.emit(SOUND, SPEECH)
    while_it_becomes_text = on_phone(ctl)
    heard(ctl, "Freefall, open notepad")

    assert while_it_becomes_text["title"] == "Transcribing"
    assert ctl._runner.calls[-1] == ("submit", "open notepad")
    assert (on_phone(ctl)["kind"], on_phone(ctl)["line"]) == ("busy", "open notepad")


def test_the_phone_shows_the_steps_and_the_whole_answer(phone):
    ctl = phone()
    long_answer = "It is a photo of a car. " * 60
    ctl.phoned.emit(SOUND, SPEECH)
    heard(ctl, "what is this? " + "really " * 30)
    line = on_phone(ctl)["line"]
    say(ctl, events.TASK, "x", state="active")
    say(ctl, events.SAY, long_answer)
    say(ctl, events.LABEL, "Listening")
    result = on_phone(ctl)
    ctl.hud.hide()

    assert line.endswith("really") and len(line) > 200  # the card here cuts it
    assert (result["kind"], result["title"]) == ("result", "Done") and long_answer.strip() in result["text"]
    assert on_phone(ctl) == result  # still there to read when the card here is gone


def test_the_microphone_here_is_shut_while_the_phone_is_talked_into(phone):
    ctl = phone()

    ctl.phoned.emit(TALKING, True)
    during = ctl.listener.paused
    ctl.phoned.emit(SOUND, SPEECH)
    after = ctl.listener.paused
    ctl.phoned.emit(TALKING, True)
    ctl._phone_limit.timeout.emit()  # the phone went away with the button held

    assert during and not after and not ctl.listener.paused


def test_talking_here_and_there_at_once_keeps_the_microphone_shut_until_both_are_done(phone):
    ctl = phone()
    ctl.recorder.recording = True
    ctl.phoned.emit(TALKING, True)
    ctl.phoned.emit(SOUND, SPEECH)
    while_talking_here = (ctl.listener.paused, list(ctl.texts))
    ctl._finish_talking()
    heard(ctl, "open paint")
    heard(ctl, "and draw a boat")

    assert while_talking_here == (True, []) and not ctl.listener.paused
    assert ctl._runner.calls[-1] == ("submit", "open paint") and ctl._meanwhile.waiting


def test_sentences_said_one_after_the_other_are_taken_in_order(phone):
    ctl = phone(WITH_CLAUDE.with_(phone=True))
    ctl.phoned.emit(SOUND, SPEECH)
    ctl.phoned.emit(SOUND, SPEECH + SPEECH)
    at_once = len(ctl.texts)
    heard(ctl, "open notepad")
    heard(ctl, "make it bigger")

    assert at_once == 1 and FakeClaude.made[0].task == "open notepad"
    assert [text for _number, text in FakeClaude.made[0].told] == ["make it bigger"]


def test_stop_on_the_phone_stops_the_task_and_what_waits(phone):
    ctl = phone()
    ctl.phoned.emit(SOUND, SPEECH)
    heard(ctl, "open notepad")
    ctl.phoned.emit(SOUND, SPEECH)
    ctl.phoned.emit(SOUND, SPEECH)

    ctl.phoned.emit(STOP, None)

    assert ("stop_task",) in ctl._runner.calls and not ctl._phone_said


def test_stop_also_calls_off_what_is_still_becoming_text(phone):
    ctl = phone()
    ctl.phoned.emit(SOUND, SPEECH)
    ctl.phoned.emit(STOP, None)

    heard(ctl, "open notepad")

    assert not [call for call in ctl._runner.calls if call[0] == "submit"] and on_phone(ctl)["kind"] == "none"
    ctl.phoned.emit(SOUND, SPEECH)
    heard(ctl, "open paint")  # what comes after the stop is a request like any other
    assert ctl._runner.calls[-1] == ("submit", "open paint")


def test_a_stop_on_the_pc_calls_off_what_the_phone_said_before_it(phone):
    ctl = phone(WITH_CLAUDE.with_(phone=True))
    ctl.submit("open notepad")
    ctl.phoned.emit(SOUND, SPEECH)
    ctl.phoned.emit(SOUND, SPEECH)
    say(ctl, events.STOPPED, "You pressed Esc twice.")

    heard(ctl, "make it bigger")

    assert not ctl.texts and FakeClaude.made[0].told == [] and not ctl._phone_said


def test_switching_it_off_calls_off_what_the_phone_said_but_not_what_was_said_here(phone):
    ctl = phone()
    ctl.phoned.emit(SOUND, SPEECH)
    ctl._apply(ctl.settings.with_(phone=False))
    heard(ctl, "open notepad")
    from_the_phone = [call for call in ctl._runner.calls if call[0] == "submit"]
    ctl._apply(ctl.settings.with_(phone=True))
    ctl._to_text(SPEECH)  # with the shortcut held
    ctl._apply(ctl.settings.with_(phone=False))
    heard(ctl, "open paint")

    assert from_the_phone == [] and ctl._runner.calls[-1] == ("submit", "open paint")


def test_a_question_that_goes_away_by_itself_lets_the_next_sentence_through(phone):
    ctl = phone()
    ctl.submit("send the mail")
    say(ctl, events.CONFIRM, "Send it", confirm_id="c1", countdown_s=60)
    ctl.phoned.emit(SOUND, SPEECH)
    during = len(ctl.texts)

    say(ctl, events.LABEL, "Thinking")

    assert during == 0 and len(ctl.texts) == 1


def test_saying_stop_into_the_phone_stops_the_task(phone):
    ctl = phone()
    ctl.phoned.emit(SOUND, SPEECH)
    heard(ctl, "open notepad")

    ctl.phoned.emit(SOUND, SPEECH)
    heard(ctl, "Stop.")

    assert ("stop_task",) in ctl._runner.calls


def test_a_question_can_be_answered_on_the_phone_but_only_the_one_that_is_up(phone):
    ctl = phone()
    ctl.submit("send the mail")
    say(ctl, events.CONFIRM, "Send the mail to Dana", confirm_id="c2", countdown_s=60)
    shown = on_phone(ctl)

    ctl.phoned.emit(ANSWER, ("c1", True))
    after_an_old_one = (ctl.hud.asking, ctl._runner.calls[-1])
    ctl.phoned.emit(ANSWER, ("c2", True))
    ctl.phoned.emit(ANSWER, ("c2", False))

    assert (shown["kind"], shown["text"], shown["id"]) == ("asking", "Send the mail to Dana", "c2")
    assert after_an_old_one[0] and after_an_old_one[1][0] == "submit"
    assert [call for call in ctl._runner.calls if call[0] == "confirm"] == [("confirm", "c2", True)]
    assert on_phone(ctl)["kind"] == "busy"


def test_what_is_said_while_a_question_is_up_waits_for_the_answer(phone):
    ctl = phone()
    ctl.submit("send the mail")
    say(ctl, events.CONFIRM, "Send it", confirm_id="c1", countdown_s=60)

    ctl.phoned.emit(SOUND, SPEECH)
    during = (ctl.hud.asking, len(ctl.texts))
    ctl.phoned.emit(ANSWER, ("c1", False))

    assert during == (True, 0) and len(ctl.texts) == 1


def test_a_planner_that_was_never_agreed_to_gets_nothing_from_a_phone(phone, world):  # noqa: F811
    ctl = phone(settings.Settings(phone=True))

    ctl.phoned.emit(SOUND, SPEECH)

    assert ctl.texts == [] and world.asked == [] and on_phone(ctl)["text"] == phone_control.FIRST_REQUEST


def test_too_short_a_sentence_and_a_missing_speech_model_are_said_on_the_phone(phone, monkeypatch):
    ctl = phone()
    ctl.phoned.emit(SOUND, b"\x00" * 100)
    short = on_phone(ctl)["text"]
    monkeypatch.setattr(phone_control.voice, "speech_problem", lambda _model: "There is no speech model.")
    ctl.phoned.emit(SOUND, SPEECH)

    assert short == "Hold the button while you talk." and on_phone(ctl)["text"] == "There is no speech model."
    assert ctl.texts == []


def test_the_switch_opens_and_shuts_the_way_and_nothing_gets_through_a_shut_one(phone, world):  # noqa: F811
    ctl = phone(ACCEPTED)
    ctl.phoned.emit(SOUND, SPEECH)
    before = list(ctl.phone.done)

    ctl.window.phone.switch.click()
    ctl.phoned.emit(TALKING, True)
    ctl.window.phone.switch.click()
    ctl.phoned.emit(SOUND, SPEECH)

    assert before == [] and ctl.phone.done == [("open", 0), "shut"] and ctl.texts == []
    assert [saved.phone for saved in world.saved] == [True, False] and not ctl.listener.paused


def test_the_code_is_shown_and_its_place_kept_for_next_time(phone, world):  # noqa: F811
    ctl = phone()
    page = ctl.window.phone

    ctl.phone_link_changed.emit(LinkState(OPEN, "https://my-pc.example.ts.net:8725/#key", 8725))
    code = (page.scan.isHidden(), len(page.code.squares))
    ctl.phone_link_changed.emit(LinkState(PROBLEM, problem="Tailscale is off", page=""))

    assert code[0] is False and code[1] > 20 and world.saved[-1].phone_port == 8725
    assert page.scan.isHidden() and page.code.squares == () and page.note.text() == "Tailscale is off"
    assert not page.code.grab().isNull()


def test_the_page_says_when_a_phone_is_there(phone):
    ctl = phone()
    ctl.phone_link_changed.emit(LinkState(OPEN, "https://my-pc.example.ts.net:8725/#key", 8725))
    alone = ctl.window.phone.note.text()
    ctl.phone.phone_is_here = True
    ctl.window.phone._look.timeout.emit()

    assert "No phone" in alone and "connected" in ctl.window.phone.note.text()


def test_freefall_is_not_idle_while_the_phone_is_talked_into(phone):
    ctl = phone()
    before = ctl._is_idle()
    ctl.phoned.emit(TALKING, True)

    assert before and not ctl._is_idle()


def test_quitting_closes_the_way_and_a_restart_forgets_what_waited(phone):
    ctl = phone(real_restart=True, connected=False)
    ctl._phone_said.append(SPEECH)
    ctl._closing = True  # no brain is started for this
    ctl._restart(new_brain=False)
    forgotten = not ctl._phone_said
    ctl.quit()

    assert forgotten and ctl.phone.done == ["close"]


def test_the_tray_opens_the_page_with_the_code(phone):
    ctl = phone()

    ctl.tray.phone_action.trigger()

    assert ctl.window.isVisible() and ctl.window.page == "phone"
    ctl.window.hide()
