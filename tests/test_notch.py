"""Freefall in the notch of a MacBook. The notch is made up, so this runs on every computer."""

import time

import pytest
from PySide6.QtCore import QPoint, QRect, QRectF
from PySide6.QtWidgets import QApplication, QWidget

from freefall_win import settings
from freefall_win.system import desk
from freefall_win.ui import notch as notch_module
from freefall_win.ui import theme
from freefall_win.ui.hud import Hud
from freefall_win.ui.listening_pill import AWAKE, IDLE, MISSED, ListeningPill
from freefall_win.ui.notch import Shape, notch_on
from freefall_win.ui.prompt_bar import PromptBar

NOTCH = (663.5, 0.0, 185.0, 32.0)
MACBOOK = QRect(0, 33, 1512, 949)  # below its menu bar
BESIDE_IT = QRect(1512, -98, 1920, 1055)  # another monitor
SMALL = 272  # the sign that is there while Freefall works


@pytest.fixture
def shape(qapp, monkeypatch):
    """A MacBook with one more monitor, where nothing has to be waited for."""
    monkeypatch.setattr(desk, "notches", lambda: [NOTCH])
    monkeypatch.setattr(desk, "animations_on", lambda: False)
    monkeypatch.setattr(desk, "hide_from_capture", lambda _view: True)
    monkeypatch.setattr(desk, "set_click_through", lambda _view, _on: None)
    monkeypatch.setattr(desk, "take_foreground", lambda _view: True)
    monkeypatch.setattr(desk, "restore_foreground", lambda _window: None)
    monkeypatch.setattr(desk, "foreground_window", lambda: 0)
    monkeypatch.setattr(Shape, "_shared", None)
    yield Shape.shared()
    Shape.shared().hide()


@pytest.fixture
def show(shape):
    """Shows windows on the MacBook, and hides them again."""
    shown = []

    def show(window: QWidget) -> QWidget:
        shown.append(window)
        if isinstance(window, Hud):
            window.set_screen(MACBOOK)
        return window

    yield show
    for window in shown:
        window.hide()


def parts_under_the_notch(window: QWidget) -> list[QWidget]:
    """What is drawn where the screen has a hole."""
    QApplication.processEvents()  # everything finds its place
    hidden = QRectF(*NOTCH).toAlignedRect()
    parts = [w for w in window.findChildren(QWidget) if w.isVisible() and not w.findChildren(QWidget)]
    boxes = {part: QRect(part.mapTo(window, QPoint()) + window.pos(), part.size()) for part in parts}
    return [part for part, box in boxes.items() if box.intersects(hidden)]


def black(window: QWidget) -> tuple[int, int]:
    """How big the shape is that this window needs."""
    return window.width() - 2 * theme.SHADOW, window.height() - theme.SHADOW


# ------------------------------------------------------------------ where the notch is
def test_only_the_screen_with_the_notch_has_one(shape):
    whole_screen = QRect(0, 0, 1512, 982)  # the menu bar hides itself

    assert notch_on(MACBOOK) == notch_on(whole_screen) == QRectF(*NOTCH)
    assert notch_on(BESIDE_IT) is None and notch_on(QRect(0, 982, 1512, 900)) is None


# ------------------------------------------------------------------ the bar
def test_the_bar_hangs_from_the_notch_and_nothing_is_hidden_behind_it(shape, show):
    bar = show(PromptBar())
    bar.show_settings(settings.Settings(planner="claude"))

    bar.open(MACBOOK)

    assert bar.y() == 0 and bar.x() + bar.width() / 2 == 756
    assert parts_under_the_notch(bar) == []
    assert black(bar)[0] == theme.PROMPT_WIDTH and 60 <= black(bar)[1] <= 84
    assert shape.isVisible() and tuple(shape.size_now)[:2] == black(bar)


def test_the_planner_stays_in_sight_beside_the_notch_while_the_user_types(shape, show):
    bar = show(PromptBar())
    bar.open(MACBOOK)

    bar.field.setText("sort my downloads by date")

    assert bar.planner_chip.isVisible() and bar.field.width() > 400


def test_every_planner_has_a_name_that_fits_beside_the_notch(shape, show):
    bar = show(PromptBar())
    bar.open(MACBOOK)
    for planner in settings.PLANNER_NAMES:
        bar.show_settings(settings.Settings(planner=planner))
        bar.place(MACBOOK)
        QApplication.processEvents()

        assert parts_under_the_notch(bar) == [], planner


def test_on_another_monitor_the_bar_is_the_one_it_always_was(shape, show):
    always, bar = show(PromptBar()), show(PromptBar())
    always.open(BESIDE_IT)
    bar.open(MACBOOK)
    bar.hide()

    bar.open(BESIDE_IT)
    QApplication.processEvents()

    assert bar.geometry() == always.geometry() and bar.panel.geometry() == always.panel.geometry()
    for mine, its in ((bar.planner_chip, always.planner_chip), (bar.mode_chip, always.mode_chip)):
        assert mine.mapTo(bar, QPoint()) == its.mapTo(always, QPoint()) and mine.size() == its.size()
    assert bar.styleSheet() == always.styleSheet() and not shape.isVisible() and bar.chute.isVisible()


def test_it_is_as_black_as_the_notch_in_light_mode_too(shape, show):
    bar = show(PromptBar())
    bar.open(MACBOOK)
    in_notch = bar.greys
    bar.open(BESIDE_IT)

    assert in_notch.card == "#000000" and in_notch.name == "night" and bar.greys is theme.shade()


# ------------------------------------------------------------------ the card
def test_while_it_works_there_is_only_a_small_sign_beside_the_notch(shape, show):
    card = show(Hud())
    card.show_busy("Thinking")
    card._told()  # the first time it says how to stop

    card.show_action("Clicking", 3)

    assert black(card) == (SMALL, 32) == tuple(shape.size_now)[:2]
    assert card.ears.marks.isVisible() and card.ears.marks.steps == 3 and not card.panel.isVisible()
    assert parts_under_the_notch(card) == []


def test_the_first_task_says_how_to_stop_and_the_next_one_does_not(shape, show):
    card = show(Hud())

    card.show_busy("Thinking")
    card.show_step("open Notes")
    first = card.stop_hint.isVisible()
    card._told()
    after_a_while = card.stop_hint.isVisible()
    card.show_result("Done", "Opened Notes.", "done")
    card.clear()
    card.show_busy("Thinking")

    assert (first, after_a_while, card.stop_hint.isVisible()) == (True, False, False)


def test_becoming_text_is_no_task_yet(shape, show):
    card = show(Hud())

    card.show_busy("Transcribing")

    assert black(card) == (SMALL, 32) and not card._knows_how_to_stop


def test_what_the_user_said_meanwhile_comes_down_for_a_moment(shape, show):
    card = show(Hud())
    card.show_busy("Working")
    card._told()

    card.show_news("heard: the blue one")
    down = card.step.isVisible() and card.step.text() == "heard: the blue one"
    card._told()

    assert down and not card.step.isVisible() and black(card) == (SMALL, 32)


def test_a_pause_a_question_and_an_answer_come_down(shape, show):
    card = show(Hud())
    sizes = []
    card.show_busy("Paused")
    card.show_step("You are using the mouse.")
    sizes.append((black(card), card.ears.title.text(), parts_under_the_notch(card)))
    card.show_confirm("c1", "Move 14 files to the Trash", 42)
    QApplication.processEvents()
    asked = (card.state.isVisible(), card.allow_button.isVisible(), card.ears.note.text(), card.countdown.isVisible())
    sizes.append((black(card), "", parts_under_the_notch(card)))
    card.show_result("Done", "Sorted.", "done")
    sizes.append((black(card), card.ears.title.text(), parts_under_the_notch(card)))

    assert asked == (True, True, "42 s", False)  # the title is too long to end before the notch
    assert all(size[0] == theme.NOTCH_CARD_WIDTH and size[1] > 60 for size, _title, _under in sizes)
    assert [title for _size, title, _under in sizes] == ["Paused", "", "Done"]
    assert all(under == [] for _size, _title, under in sizes)
    assert not card.ears.note.isVisible() and not card.ears.marks.isVisible()


def test_the_bars_move_with_the_voice(shape, show):
    card = show(Hud())
    card.show_listening()

    card.show_level(0.0)
    silent = card.ears.bars.level
    card.show_level(0.72)

    assert black(card) == (SMALL, 32) and card.ears.bars.isVisible()
    assert (silent, card.ears.bars.level) == (0.0, 0.7)


def test_a_card_that_moves_to_another_monitor_leaves_the_notch(shape, show):
    always, card = show(Hud()), show(Hud())
    for each, rect in ((always, BESIDE_IT), (card, MACBOOK)):
        each.set_screen(rect)
        each.show_result("Done", "Your downloads are sorted.", "done")
    was = shape.isVisible()

    card.set_screen(BESIDE_IT)
    card.show_result("Done", "Your downloads are sorted.", "done")
    QApplication.processEvents()

    assert was and not shape.isVisible() and card.geometry() == always.geometry()
    assert card.state.isVisible() and card.chute.isVisible() and card.windowOpacity() == 1.0


# ------------------------------------------------------------------ always listening
def test_the_listening_sign_has_words_only_for_something_new(shape, show):
    sign = show(ListeningPill())
    seen = {}
    for state in (IDLE, AWAKE, MISSED, IDLE):
        sign.show_state(state, "freefall")
        sign.present(MACBOOK)
        QApplication.processEvents()
        seen[state] = (sign.label.isVisible(), black(sign)[1] > 40, parts_under_the_notch(sign))

    assert seen == {IDLE: (False, False, []), AWAKE: (True, True, []), MISSED: (True, True, [])}


# ------------------------------------------------------------------ the shape
def until(done, limit_s=5.0):
    end = time.monotonic() + limit_s
    while not done() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.003)
    return done()


def test_it_grows_out_of_the_notch_and_goes_back_into_it(shape, show, monkeypatch):
    monkeypatch.setattr(desk, "animations_on", lambda: True)
    bar = show(PromptBar())

    bar.open(MACBOOK)
    first, unseen = tuple(shape.size_now)[:2], bar.windowOpacity()
    grown = until(lambda: not shape.growing and bar.windowOpacity() == 1.0) and tuple(shape.size_now)[:2] == black(bar)
    bar.close_bar()
    going = shape.isVisible() and not bar.isVisible()
    gone = until(lambda: not shape.isVisible())

    assert first == (185.0, 32.0) and unseen == 0.0 and grown
    assert going and gone and tuple(shape.size_now)[:2] == (185.0, 32.0)


def test_from_the_bar_to_the_small_sign_it_does_not_start_again(shape, show, monkeypatch):
    bar, card = show(PromptBar()), show(Hud())
    card._knows_how_to_stop = True
    bar.open(MACBOOK)
    size = shape.size_now
    monkeypatch.setattr(desk, "animations_on", lambda: True)

    bar.close_bar()
    card.show_busy("Thinking")

    assert shape.size_now == size and shape._to.width == SMALL  # it shrinks from where it was
    assert until(lambda: not shape.growing) and shape.isVisible() and shape.size_now.width == SMALL


def test_the_window_of_the_shape_keeps_its_size_while_it_grows(shape, show):
    card = show(Hud())
    card.show_listening()
    small = shape.geometry()
    card.show_result("Done", "Sorted.", "done")

    assert shape.geometry() == small and small.width() == notch_module.ROOM[0]


def test_an_answer_of_any_length_has_room(shape, show):
    card = show(Hud())
    card.show_result("Done", "\n".join(["line"] * 60), "done")

    assert shape.height() >= card.height()


def test_nothing_is_left_on_the_screen_at_rest(shape, show):
    card = show(Hud())
    card.show_result("Done", "Sorted.", "done")

    card.hide()

    assert not shape.isVisible() and shape._held == {} and not shape.growing
