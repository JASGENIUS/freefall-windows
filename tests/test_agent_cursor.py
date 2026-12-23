import time
from itertools import pairwise

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from freefall_win import settings
from freefall_win.ui import agent_cursor as cursor_module
from freefall_win.ui.agent_cursor import AgentCursor, step_tag
from freefall_win.ui.parachute import REACH, SILKS, draw_pointer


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
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.mark.parametrize("shape", settings.POINTERS)
def test_it_appears_with_its_tip_on_the_target_and_lets_clicks_through(cursor, shape):
    widget, placed, flags = cursor
    widget.wear(shape, "orange")
    reach, scale = REACH[shape], widget.devicePixelRatioF()

    widget.point_at(500, 400)

    spot = (round(500 - reach.left * scale), round(400 - reach.above * scale))
    assert widget.isVisible() and widget.tip == (500, 400) and placed[-1] == spot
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


def drawn_box(shape: str, colour: str) -> tuple[int, int, int, int]:
    """How far what is drawn reaches from the tip: left, up, right and down."""
    image = QImage(120, 120, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw_pointer(painter, QPointF(60, 60), shape, colour)
    painter.end()
    seen = [(x - 60, y - 60) for x in range(120) for y in range(120) if image.pixelColor(x, y).alpha() > 128]
    across, down = [x for x, _ in seen], [y for _, y in seen]
    return -min(across), -min(down), max(across), max(down)


@pytest.mark.parametrize("colour", settings.POINTER_COLOURS)
def test_every_shape_points_at_the_spot_and_fits_in_its_window(qapp, colour):
    boxes = {shape: drawn_box(shape, colour) for shape in settings.POINTERS}

    for pointed in ("parachute", "arrow"):
        left, up, right, down = boxes[pointed]
        assert left <= 2 and up <= 2 and right > 10 and down > 20  # its point is its top left corner
    assert max(boxes["dot"]) - min(boxes["dot"]) <= 1  # around the spot
    assert all(
        box[0] < REACH[s].left and box[1] < REACH[s].above and box[3] < REACH[s].below for s, box in boxes.items()
    )


def test_every_choice_in_the_settings_can_be_drawn():
    assert set(REACH) == set(settings.POINTERS) and set(SILKS) == set(settings.POINTER_COLOURS)


def test_another_shape_keeps_pointing_at_the_same_spot(cursor):
    widget, placed, _ = cursor
    widget.point_at(500, 400)

    widget.wear("dot", "red")

    reach, scale = REACH["dot"], widget.devicePixelRatioF()
    assert widget.tip == (500, 400) and placed[-1] == (
        round(500 - reach.left * scale),
        round(400 - reach.above * scale),
    )


@pytest.mark.parametrize("target, swings", [((900, 100), 1), ((-700, 100), -1), ((100, 900), -1), ((100, -700), 1)])
def test_the_canopy_swings_behind_the_tip_and_then_hangs_still(cursor, monkeypatch, target, swings):
    widget, _, _ = cursor
    monkeypatch.setattr(cursor_module.win32, "animations_on", lambda: True)
    widget.point_at(100, 100)
    before = widget.angle

    widget.point_at(*target)
    moving = widget.angle
    until = time.monotonic() + 10
    while widget.angle != 0 and time.monotonic() < until:
        QApplication.processEvents()
        time.sleep(0.005)

    assert before == 0 and moving == swings * cursor_module.MAX_LEAN and widget.angle == 0


def test_it_does_not_sway_when_windows_shows_no_animations(cursor):
    widget, _, _ = cursor
    widget.point_at(100, 100)

    widget.point_at(900, 100)

    assert widget.angle == 0


@pytest.mark.parametrize("shape", settings.POINTERS)
def test_it_paints_without_error(cursor, shape):
    widget, _, _ = cursor
    widget.wear(shape, "white")
    widget.point_at(100, 100)

    image = widget.grab().toImage()

    assert image.width() >= widget.width() and image.pixelColor(image.rect().center()).isValid()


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
