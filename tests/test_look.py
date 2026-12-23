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


def test_the_windows_follow_light_and_dark_mode(panel, monkeypatch):
    light = panel.greys
    monkeypatch.setattr(theme, "shade", lambda: theme.NIGHT)

    panel._dress()  # what Qt calls when Windows changes its mode

    assert light is theme.DAY and panel.greys is theme.NIGHT and theme.NIGHT.ink in panel.styleSheet()


def test_a_loud_panel_is_the_other_way_around(panel):
    panel.set_signal(theme.YOUR_TURN, loud=True)
    loud = panel.greys
    panel.set_signal(theme.AT_WORK)

    assert (loud, panel.greys) == (theme.NIGHT, theme.DAY)


def contrast(one: str, other: str) -> float:
    def light(name: str) -> float:
        parts = [int(name[n : n + 2], 16) / 255 for n in (1, 3, 5)]
        red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("greys", [theme.DAY, theme.NIGHT], ids=lambda greys: greys.name)
def test_all_text_can_be_read_in_both_modes(greys):
    behind = (greys.window, greys.rail, greys.card, greys.hover, greys.picked)

    assert all(contrast(greys.ink, colour) >= 7 for colour in behind) and contrast(greys.on_ink, greys.ink) >= 7
    assert all(contrast(greys.soft, colour) >= 4.5 for colour in (greys.window, greys.rail, greys.card))
    assert contrast(greys.edge, greys.card) >= 3 and contrast(greys.edge, greys.window) >= 3


def test_whether_windows_wants_animations_can_be_read():
    spec = importlib.util.find_spec("freefall_win.win32")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)

    assert isinstance(fresh.animations_on(), bool)
