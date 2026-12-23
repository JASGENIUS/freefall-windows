import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPalette

from freefall_win.ui import hud as hud_module
from freefall_win.ui import theme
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
    assert hud.state.text() == "Working" and not hud.work_row.isHidden() and hud.confirm_row.isHidden()


def test_a_question_makes_the_card_clickable_and_shows_the_step(card):
    hud, passes_clicks, _ = card

    hud.show_confirm("c1", "press return", 60)

    assert passes_clicks[-1] is False
    assert not hud.confirm_row.isHidden() and "press return" in hud.body.text()
    assert hud.countdown.text() == "60 s" and hud.state.text() == "Allow this step?"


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

    assert passes_clicks[-1] is False and hud.work_row.isHidden()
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

    assert hud.state.text() == "Listening" and hud.work_row.isHidden() and passes_clicks[-1] is True


def test_a_question_without_a_time_limit_is_not_answered_by_the_card(card):
    hud, _, answers = card

    hud.show_confirm("c1", "press return", 0)

    assert not hud._countdown_timer.isActive() and hud.countdown.text() == "" and answers == []


def test_text_from_the_planner_is_shown_as_written_and_a_long_question_is_cut(card):
    from PySide6.QtCore import Qt

    hud, _, _ = card

    hud.show_confirm("c1", "<b>Allow</b> " + "x" * 1000, 60)

    assert hud.step.textFormat() == Qt.TextFormat.PlainText and hud.state.textFormat() == Qt.TextFormat.PlainText
    assert (
        hud.body.textFormat() == Qt.TextFormat.PlainText
        and len(hud.body.text().replace(hud_module.BREAK_HERE, "")) < 400
    )


def test_the_words_have_the_panels_colours_from_the_first_time_it_is_shown(card, monkeypatch):
    """They kept the old colour until the second time: Qt passes a new style on only to what it has drawn."""
    hud, _, _ = card
    monkeypatch.setattr(theme, "shade", lambda: theme.NIGHT)
    hud._dress()

    hud.show_busy("Thinking")
    dark = hud.state.palette().color(QPalette.ColorRole.WindowText).name().upper()
    monkeypatch.setattr(theme, "shade", lambda: theme.DAY)
    hud._dress()
    light = hud.state.palette().color(QPalette.ColorRole.WindowText).name().upper()

    assert (dark, light) == (theme.NIGHT.ink, theme.DAY.ink)


def test_the_colour_says_whose_turn_it_is(card):
    hud, _, _ = card
    worn = []
    for show in (
        lambda: hud.show_busy("Working"),
        lambda: hud.show_busy("Paused"),
        lambda: hud.show_confirm("c1", "press return", 60),
        lambda: hud.show_result("Problem", "No.", "error"),
        lambda: hud.show_result("Done", "Yes.", "done"),
    ):
        show()
        worn.append(hud.signal)

    assert worn == [theme.AT_WORK, theme.YOUR_TURN, theme.YOUR_TURN, theme.WRONG, theme.TO_READ]


def test_the_request_is_back_on_the_card_after_a_question(card):
    hud, _, _ = card
    hud.show_busy("Thinking")
    hud.show_step("open notepad")

    hud.show_confirm("c1", "press return", 60)
    asked = hud.step.isHidden()
    hud.allow_button.click()
    hud.show_busy("Working")

    assert asked and not hud.step.isHidden() and hud.step.text() == "open notepad" and hud.body.isHidden()


def test_the_hint_for_talking_goes_once_they_have_talked(card):
    hud, _, _ = card
    hud.show_listening()
    hint = hud.step.text()

    hud.show_busy("Transcribing")

    assert "Let go" in hint and hud.step.isHidden() and hud.step.text() == ""


def test_a_question_shows_all_of_a_long_path(card):
    """They have to see what they agree to. A word wider than the card used to run off its edge."""
    hud, _, _ = card
    path = "C:\\Users\\someone\\Documents\\" + "a-very-long-folder-name\\" * 4 + "taxes.xlsx"

    hud.show_confirm("c1", f"Delete {path} for good", 60)

    room = QRect(0, 0, hud.body.width(), 10_000)
    needed = hud.body.fontMetrics().boundingRect(room, Qt.TextFlag.TextWordWrap, hud.body.text())
    assert (
        needed.width() <= hud.body.width()
        and hud.body.text().replace(hud_module.BREAK_HERE, "") == f"Delete {path} for good"
    )


def test_a_question_that_is_cut_says_so(card):
    hud, _, _ = card

    hud.show_confirm("c1", "send it " * 200, 60)

    assert hud.body.text().endswith(" ...")
