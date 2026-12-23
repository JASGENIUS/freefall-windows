"""The shared pieces of the look: the hanging panel, the step marks, the icon and the pictures of the controls."""

import importlib.util
import time
import tomllib
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from freefall_win import win32
from freefall_win.ui import theme, widgets
from freefall_win.ui.widgets import FloatingPanel, StepMarks, app_icon


@pytest.fixture
def panel(qapp, monkeypatch):
    monkeypatch.setattr(win32, "hide_from_capture", lambda _hwnd: True)
    panel = FloatingPanel(200, takes_focus=False)
    panel.panel.setFixedHeight(60)
    yield panel
    panel.hide()


def test_a_panel_comes_down_from_the_edge_and_ends_where_it_belongs(panel, screen, monkeypatch):
    monkeypatch.setattr(win32, "animations_on", lambda: True)
    panel.place(screen)

    panel.show()
    first, window = panel.panel.y(), panel.y()
    until = time.monotonic() + 5
    while panel.panel.y() != 0 and time.monotonic() < until:
        QApplication.processEvents()
        time.sleep(0.005)

    # The window itself never moves: above this screen there may be another one.
    assert first < 0 and panel.panel.y() == 0 and (window, panel.y()) == (screen.y(), screen.y())


def test_with_animations_off_in_windows_it_is_there_at_once(panel, screen):
    panel.place(screen)

    panel.show()

    assert panel.panel.y() == 0


def test_the_marks_of_a_long_job_get_narrower_and_never_leave_the_card(qapp):
    marks = StepMarks()
    marks.resize(180, widgets.MARK_HEIGHT)
    for steps in (0, 3, 10, 40, 400):
        marks.set_steps(steps)
        drawn = marks.marks()
        assert len(drawn) == steps + 1 and drawn[-1].right() <= 180 and all(mark.width() > 0 for mark in drawn)


def test_the_marks_only_blink_while_they_can_be_seen(qapp):
    marks = StepMarks()
    before = marks._blink.isActive()
    marks.show()
    shown = marks._blink.isActive()
    marks.hide()

    assert (before, shown, marks._blink.isActive()) == (False, True, False)


def test_the_icon_is_drawn_for_every_size_windows_asks_for(qapp):
    assert {size.width() for size in app_icon().availableSizes()} == set(widgets.ICON_SIZES)


def test_the_pictures_of_the_controls_are_there_and_go_into_the_package():
    packed = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["tool"]["setuptools"]["package-data"]

    assert theme.missing_pictures() == [] and "ui/art/*.svg" in packed["freefall_win"]
    assert {path.stem for path in theme.ART.glob("*.svg")} == set(theme.PICTURES)


def test_whether_windows_wants_animations_can_be_read():
    spec = importlib.util.find_spec("freefall_win.win32")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)

    assert isinstance(fresh.animations_on(), bool)
