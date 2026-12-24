import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QSystemTrayIcon

from freefall_win import __version__, protocol, settings, words
from freefall_win.ui import prompt_bar as prompt_module
from freefall_win.ui.prompt_bar import PromptBar
from freefall_win.ui.tray import Tray

ACTING = settings.Settings(planner=settings.PLANNER_CLAUDE, mode=protocol.MODE_DRIVE, drive_consent=True, display=2)


@pytest.fixture
def bar(qapp, screen, monkeypatch):
    restored = []
    monkeypatch.setattr(prompt_module.desk, "foreground_window", lambda: 4242)
    monkeypatch.setattr(prompt_module.desk, "restore_foreground", restored.append)
    bar = PromptBar()
    sent = []
    bar.submitted.connect(sent.append)
    bar.open(screen)
    yield bar, sent, restored
    bar.hide()


def test_enter_sends_the_trimmed_request_and_gives_focus_back(bar):
    prompt, sent, restored = bar
    prompt.field.setText("  open notepad  ")

    prompt.field.returnPressed.emit()

    assert sent == ["open notepad"] and not prompt.isVisible()
    assert restored == [4242]


def test_enter_on_an_empty_field_sends_nothing(bar):
    prompt, sent, _ = bar
    prompt.field.setText("   ")

    prompt.field.returnPressed.emit()

    assert sent == [] and prompt.isVisible()


def test_escape_closes_the_bar_without_sending(bar):
    prompt, sent, _ = bar
    prompt.field.setText("half a thought")

    prompt.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))

    assert sent == [] and not prompt.isVisible()


def test_opening_again_starts_with_an_empty_field(bar, screen):
    prompt, _, _ = bar
    prompt.field.setText("old request")

    prompt.open(screen)

    assert prompt.field.text() == ""


def test_the_chips_show_the_planner_and_mode_and_ask_to_switch(bar):
    prompt, _, _ = bar
    toggles = []
    prompt.planner_toggled.connect(lambda: toggles.append("planner"))
    prompt.mode_toggled.connect(lambda: toggles.append("mode"))

    prompt.show_settings(ACTING)
    prompt.planner_chip.click()
    prompt.mode_chip.click()

    assert prompt.planner_chip.text() == "Claude Code" and prompt.mode_chip.text() == "Act"
    assert "mouse and keyboard" in prompt.field.toolTip() and toggles == ["planner", "mode"]


def test_what_is_typed_gets_the_planners_place(bar, screen):
    prompt, _, _ = bar
    prompt.open(screen)

    empty = prompt.planner_chip.isHidden()
    prompt.field.setText("Sort my downloads by date and open the newest one")
    typing = prompt.planner_chip.isHidden(), prompt.mode_chip.isHidden()
    prompt.field.clear()

    assert (empty, typing, prompt.planner_chip.isHidden()) == (False, (True, False), False)


def test_watch_mode_says_it_only_plans(bar):
    prompt, _, _ = bar

    prompt.show_settings(settings.Settings())

    assert prompt.mode_chip.text() == "Watch" and "only show its plan" in prompt.field.toolTip()


@pytest.fixture
def tray(qapp):
    return Tray(display_count=2)


def test_the_tray_menu_ticks_the_current_choices(tray):
    tray.show_settings(ACTING)

    assert tray._planners[settings.PLANNER_CLAUDE].isChecked()
    assert tray._modes[protocol.MODE_DRIVE].isChecked() and tray._displays[2].isChecked()
    assert tray.toolTip() == "Freefall: Claude Code, Act"


def test_a_display_that_is_no_longer_there_falls_back_to_the_pointer(tray):
    tray.show_settings(settings.Settings(display=7))

    assert tray._displays[0].isChecked()


def test_menu_choices_and_a_click_on_the_icon_are_reported(tray):
    seen = []
    tray.planner_chosen.connect(lambda v: seen.append(("planner", v)))
    tray.mode_chosen.connect(lambda v: seen.append(("mode", v)))
    tray.display_chosen.connect(lambda v: seen.append(("display", v)))
    tray.ask_requested.connect(lambda: seen.append(("ask", None)))
    tray.stop_requested.connect(lambda: seen.append(("stop", None)))

    tray._planners[settings.PLANNER_CLAUDE].trigger()
    tray._modes[protocol.MODE_DRIVE].trigger()
    tray._displays[1].trigger()
    tray.stop_action.trigger()
    tray._on_activated(QSystemTrayIcon.ActivationReason.Trigger)
    tray._on_activated(QSystemTrayIcon.ActivationReason.Context)

    clicked = [] if words.IS_MAC else [("ask", None)]  # on a Mac a click opens the menu
    assert seen == [("planner", "claude"), ("mode", "drive"), ("display", 1), ("stop", None), *clicked]


def test_the_tray_shows_and_reports_whether_freefall_asks_before_risky_steps(tray):
    chosen = []
    tray.confirmations_chosen.connect(chosen.append)

    tray.show_settings(settings.Settings())
    asking = tray.confirmations_action.isChecked()
    tray.show_settings(settings.Settings(confirmations=False))
    tray.confirmations_action.trigger()

    assert asking and chosen == [True]


def test_the_bar_is_one_small_row_at_the_top_of_the_screen(bar, screen):
    prompt, _, _ = bar
    panel = prompt.panel.geometry()
    top_of_panel = prompt.y() + panel.y()

    assert top_of_panel == screen.y() + prompt_module.theme.FROM_TOP
    assert panel.width() == prompt_module.theme.PROMPT_WIDTH <= 460 and panel.height() <= 56
    assert abs((prompt.x() + panel.center().x()) - screen.center().x()) <= 1


def test_while_always_listening_the_bar_says_how_to_speak_a_request(bar):
    prompt, _, _ = bar

    prompt.show_settings(settings.Settings(listening=True))
    spoken = prompt.field.placeholderText()
    prompt.show_settings(settings.Settings(listening=True, wake_word=""))
    no_wake_word = prompt.field.placeholderText()

    assert spoken == 'Type, or say "Freefall ..."' and no_wake_word == "Type, or just say it"
    assert f'say "Open {words.NOTES_APP}"' in prompt.field.toolTip()
    prompt.show_settings(settings.Settings())
    assert prompt.field.placeholderText() == prompt_module.PLACEHOLDER


def test_the_tray_offers_all_displays_and_always_listening(qapp):
    tray = Tray(2)
    chosen = []
    tray.display_chosen.connect(chosen.append)
    tray.listening_chosen.connect(chosen.append)

    tray.show_settings(settings.Settings(display=settings.DISPLAY_ALL, listening=True))
    tray._displays[settings.DISPLAY_ALL].trigger()
    tray.listening_action.trigger()

    assert tray._displays[settings.DISPLAY_ALL].isChecked() and "listening" in tray.toolTip()
    assert chosen == [settings.DISPLAY_ALL, False]


def test_the_tray_has_the_version_a_check_for_updates_and_a_switch(tray):
    seen = []
    tray.update_requested.connect(lambda: seen.append("check"))
    tray.auto_update_chosen.connect(seen.append)

    tray.show_settings(settings.Settings())
    on = tray.auto_update_action.isChecked()
    tray.update_action.trigger()
    tray.auto_update_action.trigger()
    tray.offer_update("9.0.0")
    offered = tray.update_action.text()
    tray.offer_update("")

    assert tray.version_action.text() == f"Version {__version__}" and not tray.version_action.isEnabled()
    assert on and seen == ["check", False]
    assert offered == "Update to 9.0.0" and tray.update_action.text() == "Check for updates"


def test_the_middle_of_no_window_is_nothing():
    assert prompt_module.desk.window_centre(0) is None
