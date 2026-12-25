"""Freefall in the notch of a MacBook. The notch is made up, so this runs on every computer."""

import time

import pytest
from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QFontMetrics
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
SMALL = 260  # the sign that is there while Freefall works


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
    assert black(bar)[0] == 320 and 60 <= black(bar)[1] <= 84
    assert shape.isVisible() and tuple(shape.size_now)[:2] == black(bar)


def test_a_wider_notch_makes_a_wider_bar_and_card(shape, show, monkeypatch):
    """The same Mac, set to "More Space": the notch has more points."""
    wider = (790.0, 0.0, 220.0, 38.0)
    monkeypatch.setattr(desk, "notches", lambda: [wider])
    bar, card, room = show(PromptBar()), show(Hud()), QRect(0, 39, 1800, 1130)
    card.set_screen(room)

    card.show_result("Done", "Sorted.", "done")
    bar.open(room)
    QApplication.processEvents()

    assert black(bar)[0] == black(card)[0] == 356 and bar.x() + bar.width() / 2 == 900
    assert bar.mode_chip.mapTo(bar, QPoint()).x() + bar.x() >= 790 + 220
    assert bar.ears.height() == 38


def test_what_is_typed_gets_the_whole_line(shape, show):
    bar = show(PromptBar())
    bar.open(MACBOOK)
    empty = bar.planner_chip.isVisible()

    bar.field.setText("sort my downloads by date")
    QApplication.processEvents()

    assert empty and not bar.planner_chip.isVisible() and bar.field.width() > 280 and bar.mode_chip.isVisible()


def test_something_to_say_while_the_user_types_goes_below_the_field(shape, show):
    bar = show(PromptBar())
    bar.open(MACBOOK)
    bar.field.setText("sort my")
    low = black(bar)[1]

    bar.show_note("The microphone is gone. Plug it in again, or pick another one in the settings.")
    with_note = black(bar)[1], tuple(shape.size_now)[1], bar.note.isVisible(), bar.field.text()
    bar.open(MACBOOK)

    assert with_note == (with_note[0], with_note[0], True, "sort my") and with_note[0] > low + 20
    assert black(bar)[1] == low and not bar.note.isVisible()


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
    sizes.append((black(card), card.state.text(), parts_under_the_notch(card)))
    card.show_confirm("c1", "Move 14 files to the Trash", 42)
    QApplication.processEvents()
    asked = (card.state.isVisible(), card.allow_button.isVisible(), card.ears.note.text(), card.countdown.isVisible())
    sizes.append((black(card), card.state.text(), parts_under_the_notch(card)))
    card.show_result("Done", "Sorted.", "done")
    sizes.append((black(card), card.state.text(), parts_under_the_notch(card)))

    assert asked == (True, True, "42 s", False)
    assert all(size[0] == 320 and size[1] > 60 for size, _title, _under in sizes)
    assert [title for _size, title, _under in sizes] == ["Paused", "Allow this step?", "Done"]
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


def seen(*windows):
    return [window for window in windows if window.isVisible() and window.windowOpacity() > 0]


def test_only_the_last_one_can_be_seen(shape, show):
    """One lay under the other once, and a bit of its words stuck out below."""
    bar, card, sign = show(PromptBar()), show(Hud()), show(ListeningPill())
    sign.show_state(MISSED, "freefall")
    sign.present(MACBOOK)
    card.show_result("Done", "\n".join(["line"] * 9), "done")
    over_sign = seen(bar, card, sign)
    bar.open(MACBOOK)
    over_card, size = seen(bar, card, sign), tuple(shape.size_now)[:2]
    bar.close_bar()

    assert (over_sign, over_card, size) == ([card], [bar], black(bar)) and seen(bar, card, sign) == [card]


def test_while_it_moves_only_the_shape_can_be_seen(shape, show, monkeypatch):
    monkeypatch.setattr(desk, "animations_on", lambda: True)
    bar, card = show(PromptBar()), show(Hud())
    card._knows_how_to_stop = True

    bar.open(MACBOOK)
    opening = seen(bar, card), shape._comes is not None
    until(lambda: not shape.growing)
    there = seen(bar, card), shape._comes
    bar.close_bar()
    card.show_busy("Thinking")
    changing = seen(bar, card), shape._goes is not None, shape._comes is not None
    until(lambda: not shape.growing)

    assert opening == ([], True) and there == ([bar], None) and changing == ([], True, True)
    assert seen(bar, card) == [card] and shape._goes is shape._comes is None


def test_no_words_stick_out_of_the_shape_while_it_grows(shape, show, monkeypatch):
    monkeypatch.setattr(desk, "animations_on", lambda: True)
    card = show(Hud())
    card.show_confirm("c1", "Move 14 files to the Trash", 42)
    shape._grow.pause()
    shape._step(0.5)

    picture = shape.grab().toImage()
    ratio, low = picture.devicePixelRatio(), shape.size_now.height + theme.SHADOW + 1
    below = [picture.pixelColor(x, round(low * ratio)).alpha() for x in range(0, picture.width(), 3)]

    assert shape.size_now.height < black(card)[1] - 10 and set(below) == {0}


def test_the_sign_is_low_again_as_soon_as_there_is_nothing_to_read(shape, show):
    card = show(Hud())
    card.show_busy("Thinking")
    card.show_step("open Notes")
    QApplication.processEvents()

    card._told()

    assert black(card) == (SMALL, 32) == tuple(shape.size_now)[:2]


def test_a_line_that_is_too_long_for_a_narrow_card_gets_a_second_one(shape, show):
    card = show(Hud())
    card.show_busy("Paused")
    card.show_step("short")
    low = black(card)[1]

    wide = QFontMetrics(card.step.font()).horizontalAdvance  # how wide the letters are differs from one PC to the next
    line = "Go"
    while wide(line) <= card.step.maximumWidth() * 1.2:
        line += " on"
    card.show_step(line)
    two_lines = black(card)[1], card.step.text()
    card.show_step("open Notes and " * 40)

    assert two_lines[0] > low and two_lines[1] == line
    assert black(card)[1] == two_lines[0] and card.step.text().endswith("\u2026")


def test_a_line_that_was_cleared_does_not_come_back_with_another_notch(shape, show, monkeypatch):
    card = show(Hud())
    card.show_busy("Paused")
    card.show_step("open Notes")
    card.clear()
    monkeypatch.setattr(desk, "notches", lambda: [(790.0, 0.0, 220.0, 38.0)])
    card.set_screen(QRect(0, 39, 1800, 1130))

    card.show_result("Done", "Sorted.", "done")

    assert card.step.text() == ""


# ------------------------------------------------------------------ what macOS and Qt do around a real notch
def test_macos_pushing_the_shape_below_the_menu_bar_does_not_leave_it_there(shape, show, monkeypatch):
    """The first time a window is shown, macOS puts it below the menu bar, wherever it was meant to be."""
    show_it = Shape.show

    def shown_too_low(self):
        show_it(self)
        self.move(self.x(), 33)

    monkeypatch.setattr(Shape, "show", shown_too_low)
    card = show(Hud())

    card.show_listening()

    assert shape.y() == 0 and card.y() == 0


def test_qt_does_not_move_anything_out_of_the_way_of_the_notch(shape, show):
    """It would push all of it 32 down: the parachute hung below the notch, and words were cut in half."""
    bar, card, sign = show(PromptBar()), show(Hud()), show(ListeningPill())
    bar.open(MACBOOK)
    bar.show_note("Something to say.")
    card.show_confirm("c1", "Move 14 files to the Trash", 42)
    sign.show_state(AWAKE, "freefall")
    sign.present(MACBOOK)

    moved = Qt.WidgetAttribute.WA_ContentsMarginsRespectsSafeArea
    parts = [part for window in (bar, card, sign) for part in (window, *window.findChildren(QWidget))]
    assert len(parts) > 30 and [part for part in parts if part.testAttribute(moved)] == []
