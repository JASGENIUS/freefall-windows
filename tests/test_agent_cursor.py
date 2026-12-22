from itertools import pairwise

import pytest
from PySide6.QtWidgets import QApplication

from freefall_win.ui import agent_cursor as cursor_module
from freefall_win.ui.agent_cursor import HOTSPOT, AgentCursor, step_tag


@pytest.fixture
def cursor(qapp, monkeypatch):
    placed, flags = [], []
    monkeypatch.setattr(cursor_module.win32, "move_window", lambda _hwnd, x, y: placed.append((x, y)))
    monkeypatch.setattr(cursor_module.win32, "set_click_through", lambda _hwnd, on: flags.append(("through", on)))
    monkeypatch.setattr(cursor_module.win32, "hide_from_capture", lambda _hwnd: flags.append("hidden") or True)
    widget = AgentCursor()
    yield widget, placed, flags
    widget.hide()


def settle(widget, ms: int) -> None:
    import time

    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


def test_it_appears_with_its_tip_on_the_target_and_lets_clicks_through(cursor):
    widget, placed, flags = cursor
    inset = round(HOTSPOT * widget.devicePixelRatioF())

    widget.point_at(500, 400)

    assert widget.isVisible() and widget.tip == (500, 400) and placed[-1] == (500 - inset, 400 - inset)
    assert ("through", True) in flags and "hidden" in flags


def test_it_glides_to_the_next_target_instead_of_jumping(cursor):
    widget, placed, _ = cursor
    widget.point_at(100, 100)
    before = len(placed)

    widget.point_at(900, 500)
    settle(widget, cursor_module.GLIDE_MS + 150)

    path = placed[before:]
    assert widget.tip == (900.0, 500.0) and len(path) >= 3  # several steps on the way, then the target
    assert all(a[0] <= b[0] for a, b in pairwise(path))


def test_it_stays_a_moment_after_the_task_and_a_new_target_keeps_it(cursor):
    widget, _, _ = cursor
    widget.point_at(100, 100)

    widget.retire()
    leaving = widget._linger.isActive()
    widget.point_at(200, 200)

    assert leaving and not widget._linger.isActive() and widget.isVisible()


def test_it_paints_without_error(cursor):
    widget, _, _ = cursor
    widget.point_at(100, 100)

    image = widget.grab().toImage()

    assert image.width() >= widget.width() and image.height() >= cursor_module.HEIGHT


def test_the_tag_names_the_step_and_the_window_grows_to_fit_it(cursor):
    widget, _, _ = cursor
    widget.point_at(100, 100)
    narrow = widget.width()

    widget.say("Double-click")
    wide = widget.width()
    widget.say("   ")

    assert wide > narrow and widget.tag == "Freefall"


@pytest.mark.parametrize(
    ("line", "tag"),
    [
        ("press ctrl+l", "Ctrl+L"),
        ("press return", "Return"),
        ('type "my password is hunter2"', "Typing"),
        ("click 10 20", "Click"),
        ("double 10 20", "Double-click"),
        ("scroll 5 5 0 300", "Scroll"),
        ("drag 1 1 9 9", "Drag"),
        ("wait 400", None),
        ("move 5 5", None),
        ("press", None),
        ("", None),
    ],
)
def test_a_step_is_named_in_a_word_or_two_and_never_by_what_it_types(line, tag):
    assert step_tag(line) == tag
