import pytest

from freefall_win.ui import hud as hud_module
from freefall_win.ui.hud import MAX_BODY_CHARS, Hud, hide_delay_ms


@pytest.fixture
def card(qapp, screen, monkeypatch):
    """A status card plus the list of click-through settings it asked Windows for."""
    passes_clicks = []
    monkeypatch.setattr(hud_module.win32, "IS_WINDOWS", True)
    monkeypatch.setattr(hud_module.win32, "set_click_through", lambda _hwnd, on: passes_clicks.append(on))
    card = Hud()
    card.set_screen(screen)
    answers = []
    card.confirm_answered.connect(lambda confirm_id, approved: answers.append((confirm_id, approved)))
    yield card, passes_clicks, answers
    card.hide()


def test_while_the_planner_works_clicks_pass_through_the_card(card):
    hud, passes_clicks, _ = card

    hud.show_busy("Working")

    assert passes_clicks[-1] is True
    assert hud.state.text() == "Working" and not hud.stop_hint.isHidden() and hud.confirm_row.isHidden()


def test_a_question_makes_the_card_clickable_and_shows_the_step(card):
    hud, passes_clicks, _ = card

    hud.show_confirm("c1", "press return", 60)

    assert passes_clicks[-1] is False
    assert not hud.confirm_row.isHidden() and "press return" in hud.body.text()
    assert hud.countdown.text() == "60 s" and hud.state.text() == "Waiting for you"


@pytest.mark.parametrize("button, approved", [("allow_button", True), ("deny_button", False)])
def test_a_button_answers_the_question_once(card, button, approved):
    hud, _, answers = card
    hud.show_confirm("c1", "press return", 60)

    getattr(hud, button).click()
    getattr(hud, button).click()

    assert answers == [("c1", approved)] and hud.confirm_row.isHidden()


def test_no_answer_in_time_is_a_no(card):
    hud, _, answers = card
    hud.show_confirm("c1", "press return", 2)

    hud._tick()
    assert answers == [] and hud.countdown.text() == "1 s"
    hud._tick()

    assert answers == [("c1", False)]


def test_a_question_the_brain_moved_past_is_not_answered_later(card):
    hud, _, answers = card
    hud.show_confirm("c1", "press return", 1)

    hud.show_busy("Thinking")
    hud._tick()

    assert answers == [] and hud.confirm_row.isHidden()


def test_a_result_is_clickable_cut_to_size_and_goes_away_by_itself(card):
    hud, passes_clicks, _ = card
    answer = "x" * (MAX_BODY_CHARS + 50)

    hud.show_result("Done", answer, "done")

    assert passes_clicks[-1] is False and hud.stop_hint.isHidden()
    assert len(hud.body.text()) == MAX_BODY_CHARS
    assert hud._hide_timer.isActive() and hud._hide_timer.interval() == hide_delay_ms(answer)


def test_a_long_step_is_shortened_to_fit(card):
    hud, _, _ = card

    hud.show_step("click 1 1; " * 40)

    assert hud.step.text().endswith("…") and not hud.step.isHidden()


def test_clear_removes_the_last_answer_and_question(card):
    hud, _, _ = card
    hud.show_confirm("c1", "press return", 60)

    hud.clear()

    assert hud.body.isHidden() and hud.step.isHidden() and hud.confirm_row.isHidden()


def test_listening_shows_no_stop_hint(card):
    hud, passes_clicks, _ = card

    hud.show_listening()

    assert hud.state.text() == "Listening" and hud.stop_hint.isHidden() and passes_clicks[-1] is True


def test_a_question_without_a_time_limit_is_not_answered_by_the_card(card):
    hud, _, answers = card

    hud.show_confirm("c1", "press return", 0)

    assert not hud._countdown_timer.isActive() and hud.countdown.text() == "" and answers == []


def test_text_from_the_planner_is_shown_as_written_and_a_long_question_is_cut(card):
    from PySide6.QtCore import Qt

    hud, _, _ = card

    hud.show_confirm("c1", "<b>Allow</b> " + "x" * 1000, 60)

    assert hud.step.textFormat() == Qt.TextFormat.PlainText and hud.state.textFormat() == Qt.TextFormat.PlainText
    assert hud.body.textFormat() == Qt.TextFormat.PlainText and len(hud.body.text()) < 400
