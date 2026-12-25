from freefall_win import events
from freefall_win.events import UiEvent
from freefall_win.report import log_line, outcome, recipient_question
from freefall_win.ui.hud import HIDE_BASE_MS, HIDE_MAX_MS, hide_delay_ms


def test_a_finished_task_shows_its_answer():
    result = outcome("Opened Notepad.", "", False)

    assert (result.label, result.text, result.tone) == ("Done", "Opened Notepad.", "done")


def test_a_problem_wins_over_an_answer():
    result = outcome("partial", "Codex error: usage limit", False)

    assert (result.label, result.text, result.tone) == ("Problem", "Codex error: usage limit", "error")


def test_a_stop_is_not_shown_as_an_error():
    result = outcome("", "Stopped: Esc twice.", True)

    assert (result.label, result.tone) == ("Stopped", "idle")


def test_the_first_request_question_names_who_gets_the_screen():
    assert "OpenAI" in recipient_question("codex")
    assert "Anthropic" in recipient_question("claude")


def test_a_longer_answer_stays_on_screen_longer_up_to_a_cap():
    assert hide_delay_ms("") == HIDE_BASE_MS
    assert hide_delay_ms("x" * 100) > hide_delay_ms("x" * 10)
    assert hide_delay_ms("x" * 100_000) == HIDE_MAX_MS


def test_steps_that_were_only_planned_are_named_as_such():
    result = outcome("Opened Notepad.", "", False, planned_only=True)

    assert result.label == "Planned only" and result.tone == "idle" and result.text.endswith("Opened Notepad.")


def test_a_problem_matters_more_than_the_plan_note():
    result = outcome("", "Codex error: usage limit", False, planned_only=True)

    assert result.label == "Problem"


def test_a_simple_request_that_fails_stays_out_of_the_log():
    failed = UiEvent(
        events.ERROR, "\u201copen https://a.example/reset?token=abc\u201d did not run: stopped", {"code": "instant"}
    )
    line = log_line(failed)
    assert "token" not in line and "a.example" not in line
    assert line.startswith("error") and "instant" in line
    assert "no picture" in log_line(UiEvent(events.ERROR, "no picture of the screen", {"code": "screen"}))
