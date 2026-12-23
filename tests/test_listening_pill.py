import pytest

from freefall_win.ui import listening_pill as pill_module
from freefall_win.ui.listening_pill import HEARING, IDLE, MISSED, ListeningPill, pill_text


@pytest.fixture
def pill(qapp, monkeypatch):
    through = []
    monkeypatch.setattr(pill_module.win32, "set_click_through", lambda _hwnd, on: through.append(on))
    monkeypatch.setattr(pill_module.win32, "hide_from_capture", lambda _hwnd: True)
    pill = ListeningPill()
    yield pill, through
    pill.hide()


def test_the_pill_sits_small_at_the_top_centre_and_lets_clicks_through(pill, screen):
    shown, through = pill

    shown.present(screen)
    shown.present(screen)  # already up: only moved

    panel = shown.panel.geometry()
    assert shown.isVisible() and shown.y() + panel.y() == screen.y() + pill_module.theme.FROM_TOP
    assert panel.width() <= shown.label.sizeHint().width() + 50 and panel.height() == pill_module.theme.PILL_HEIGHT
    assert abs((shown.x() + panel.center().x()) - screen.center().x()) <= 1
    assert through == [True] or not pill_module.win32.IS_WINDOWS


def test_the_pill_says_how_to_start_a_request_and_what_it_is_doing(pill):
    shown, _ = pill

    shown.show_state(IDLE, "freefall")
    idle = shown.label.text()
    shown.show_state(HEARING, "freefall")
    hearing = shown.label.text()
    shown.show_state(MISSED, "freefall")

    assert idle == 'Listening for "Freefall"' and hearing == "Hearing you ..."
    assert shown.label.text() == 'Heard you. Start with "Freefall"' and shown.state == MISSED


def test_without_a_wake_word_the_pill_does_not_ask_for_one():
    long = pill_text(MISSED, "freefall", "well I was not\ntalking to you at all")
    assert pill_text(MISSED, "freefall", "3-4") == 'Heard "3-4"' and long == 'Heard "well I was not talking…"'
    assert pill_text(IDLE, "") == "Listening. Just say it" and "made out no words" in pill_text(MISSED, "")
