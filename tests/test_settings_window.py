"""The settings window by itself: what it shows and what it asks for. The services are stand-ins."""

import threading

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from test_controller import wait_until

from freefall_win import api_keys, model_lists, protocol, settings
from freefall_win.api_providers import API_PROVIDERS
from freefall_win.model_lists import ListProblem, Model
from freefall_win.ui import settings_window
from freefall_win.ui.general_page import shortcut_keys
from freefall_win.ui.planner_page import NAME
from freefall_win.ui.settings_window import GENERAL, IN_USE, POINTER, SettingsWindow

KEY = "made-up-key-0123456789"
SCREEN = QRect(0, 0, 1920, 1040)
MANY = tuple(Model(f"maker/model-{n}", f"Maker: Model {n}") for n in range(300))


@pytest.fixture
def window(qapp, monkeypatch):
    monkeypatch.setattr(settings_window.desk, "take_foreground", lambda _hwnd: True)
    window = SettingsWindow(2)
    yield window
    window.hide()


@pytest.fixture
def fetched(monkeypatch):
    """What the services answer, by name, and who was asked."""
    answers, asked = {}, []

    def fetch(service):
        asked.append(service)
        answer = answers.get(service, MANY)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(model_lists, "fetch", fetch)
    return answers, asked


def names(page) -> list[str]:
    rows = [page.models.topLevelItem(i).data(0, NAME) for i in range(page.models.topLevelItemCount())]
    return [name for name in rows if name]


def show(window, page, **changes) -> settings.Settings:
    current = settings.Settings(**changes)
    window.show_settings(current)
    window.open(page, SCREEN)
    return current


def test_every_planner_has_a_page_and_the_one_in_use_stands_out(window):
    show(window, GENERAL, planner="gemini")

    items = [window.pages.item(i) for i in range(window.pages.count())]
    names = [item.text() for item in items]
    permissions = [name for _page, name in settings_window.PERMISSION_ROW]  # only a Mac has them
    assert names == ["General", *permissions, "Pointer", "Phone", "Who plans", *settings.PLANNER_NAMES.values()]
    assert [item.text() for item in items if item.data(IN_USE)] == ["Gemini"]


def test_the_pointer_is_picked_by_shape_and_by_colour(window):
    show(window, POINTER, pointer="arrow", pointer_colour="red")
    page, picked = window.pointer, []
    page.chosen.connect(lambda *choice: picked.append(choice))
    before = [b.value for b in (*page.shapes.values(), *page.colours.values()) if b.isChecked()]

    page.shapes["parachute"].click()
    page.colours["pink"].click()

    assert before == ["arrow", "red"] and picked == [("parachute", "red"), ("parachute", "pink")]
    assert window.stack.currentIndex() == 1 and not window.grab().isNull()


def test_a_switch_can_be_clicked_anywhere_and_used_with_the_keyboard(window):
    show(window, GENERAL, confirmations=True)
    switch, said = window.general.confirmations, []
    window.general.confirmations_chosen.connect(said.append)

    QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=switch.rect().topLeft() + QPoint(3, 11))
    QTest.keyClick(switch, Qt.Key.Key_Space)

    assert said == [False, True] and switch.accessibleName() == "Ask before risky steps"


def test_without_a_key_nobody_is_asked_and_the_page_says_what_to_do(window, fetched):
    show(window, "openrouter")
    page = window.planner

    assert fetched[1] == [] and names(page) == list(API_PROVIDERS["openrouter"].models)
    assert "Add a key" in page.note.text() and not page.use_button.isEnabled() and page.remove_button.isHidden()


def test_with_a_key_every_model_of_the_service_can_be_searched_and_picked(window, fetched):
    api_keys.save("openrouter", KEY)
    show(window, "openrouter")
    page, picked = window.planner, []
    page.chosen.connect(lambda *choice: picked.append(choice))
    assert wait_until(lambda: "maker/model-299" in names(page))

    page.search.setText("maker 217")
    found = names(page)
    page.use_button.click()

    assert found == ["maker/model-217"] and picked == [("openrouter", "maker/model-217")]
    assert fetched[1] == ["openrouter"] and KEY not in page.key_state.text()


def test_a_model_that_is_not_listed_can_be_typed(window, fetched):
    api_keys.save("openrouter", KEY)
    show(window, "openrouter")
    page = window.planner
    assert wait_until(lambda: "maker/model-1" in names(page))

    page.search.setText("someone/brand-new-7")
    typed = page.selected
    page.search.setText("two words & more")

    assert typed == "someone/brand-new-7" and names(page) == [] and not page.use_button.isEnabled()


def test_a_model_typed_before_is_shown_as_the_one_in_use(window, fetched):
    show(window, "gemini", planner="gemini", api_models={"gemini": "gemini-of-my-own"})

    assert window.planner.selected == "gemini-of-my-own"


def test_a_service_that_does_not_answer_leaves_the_suggestions(window, fetched):
    fetched[0]["gemini"] = ListProblem("Freefall could not reach Gemini.")
    api_keys.save("gemini", KEY)
    show(window, "gemini")
    page = window.planner

    assert wait_until(lambda: "could not reach" in page.note.text())
    assert names(page) == list(API_PROVIDERS["gemini"].models) and page.use_button.isEnabled()


def test_an_error_nobody_expected_does_not_leave_the_page_waiting(window, fetched):
    fetched[0]["gemini"] = UnicodeError(f"something about {KEY}")
    api_keys.save("gemini", KEY)
    show(window, "gemini")

    assert wait_until(lambda: "went wrong" in window.planner.note.text())
    assert KEY not in window.planner.note.text()


def test_a_default_the_key_cannot_use_is_not_offered(window, fetched):
    first, second, *_others = API_PROVIDERS["gemini"].models
    fetched[0]["gemini"] = (Model("gemini-other", "Other", None), Model(second, "Second", None))
    api_keys.save("gemini", KEY)
    show(window, "gemini", planner="claude")
    page = window.planner
    assert wait_until(lambda: "gemini-other" in names(page))
    offered = names(page), page.selected

    show(window, "gemini", planner="gemini")

    assert offered == ([second, "gemini-other"], second)
    assert page.selected in (first, second) and first in names(page) and f"doesn't list {first}" in page.note.text()


def test_a_list_on_its_way_is_not_asked_for_again(window, monkeypatch):
    go, asked = threading.Event(), []

    def fetch(service):
        asked.append(service)
        go.wait(5)
        return MANY

    monkeypatch.setattr(model_lists, "fetch", fetch)
    api_keys.save("openrouter", KEY)
    current = show(window, "openrouter")
    assert wait_until(lambda: asked)
    window.show_settings(current.with_(transcript=True))
    go.set()

    assert wait_until(lambda: "maker/model-9" in names(window.planner)) and asked == ["openrouter"]


def test_a_full_name_picks_that_model_and_enter_uses_it(window, fetched):
    fetched[0]["openai"] = (Model("gpt-6-luna-x", "gpt-6-luna-x", None), Model("gpt-6-luna", "gpt-6-luna", None))
    api_keys.save("openai", KEY)
    show(window, "openai")
    page, picked = window.planner, []
    page.chosen.connect(lambda *choice: picked.append(choice))
    assert wait_until(lambda: "gpt-6-luna-x" in names(page))

    page.search.returnPressed.emit()  # nothing typed: Enter does nothing
    page.search.setText("gpt-6-luna-x")
    page.search.returnPressed.emit()

    assert picked == [("openai", "gpt-6-luna-x")]


def test_the_answer_for_an_old_key_is_thrown_away(window, monkeypatch):
    go, asked = threading.Event(), []

    def fetch(service):
        asked.append(service)
        if len(asked) == 1:
            go.wait(5)
            return (Model("only-with-the-old-key", "Old"),)
        return (Model("with-the-new-key", "New"),)

    monkeypatch.setattr(model_lists, "fetch", fetch)
    api_keys.save("gemini", KEY)
    current = show(window, "gemini")
    assert wait_until(lambda: asked)
    window.planner.key_changed("gemini")
    window.show_settings(current)
    assert wait_until(lambda: "with-the-new-key" in names(window.planner))
    go.set()
    wait_until(lambda: "only-with-the-old-key" in names(window.planner), seconds=0.3)

    assert "only-with-the-old-key" not in names(window.planner)


def test_a_service_that_does_not_say_what_its_models_see_comes_with_a_warning(window, fetched):
    fetched[0]["openai"] = (Model("gpt-6-luna", "gpt-6-luna", None),)
    api_keys.save("openai", KEY)
    show(window, "openai")

    assert wait_until(lambda: "doesn't say which models can see" in window.planner.note.text())


def test_a_key_from_a_windows_variable_is_not_used_by_looking_at_a_page(window, fetched, monkeypatch):
    for name in ("gemini", "openrouter"):
        monkeypatch.setenv(API_PROVIDERS[name].key_env, KEY)
    show(window, "gemini", planner="claude")
    looked, said = list(fetched[1]), window.planner.note.text()
    show(window, "openrouter", planner="claude")  # its list is public: no key goes out for it
    show(window, "gemini", planner="gemini")

    assert looked == [] and said == "Plan with Gemini to see every model it has."
    assert wait_until(lambda: fetched[1] == ["openrouter", "gemini"])


@pytest.mark.parametrize("page", ["openai", "claude"])
def test_a_key_in_the_wrong_field_is_no_model(window, fetched, page):
    api_keys.save("openai", KEY)
    show(window, page)

    window.planner.search.setText("sk-proj-0123456789abcdef")

    assert names(window.planner) == [] and not window.planner.use_button.isEnabled()
    assert "looks like an API key" in window.planner.note.text()


def test_a_title_with_tags_in_it_stays_text(window, fetched):
    fetched[0]["openai"] = (Model("m", '<img src="//elsewhere/a.png">', None),)
    api_keys.save("openai", KEY)
    show(window, "openai", planner="claude")
    page = window.planner
    assert wait_until(lambda: names(page) == ["m"])

    tips = [page.models.topLevelItem(i).toolTip(0) for i in range(page.models.topLevelItemCount())]
    assert not any("<img" in tip for tip in tips) and any("&lt;img" in tip for tip in tips)


def test_the_plans_need_no_key_and_codex_picks_its_own_model(window, fetched):
    show(window, "claude", planner="codex", claude_model="opus")
    page = window.planner
    claude = names(page), page.selected, page.use_button.text(), page.key_row.isHidden()
    show(window, "codex", planner="codex")

    assert claude == (["sonnet", "opus", "haiku", "fable"], "opus", "Plan with Claude Code", True)
    assert page.models.isHidden() and page.use_button.text() == "In use" and fetched[1] == []


def test_a_closed_window_asks_nobody_when_the_settings_change(window, fetched):
    api_keys.save("gemini", KEY)
    window.show_settings(settings.Settings(planner="gemini"))

    assert fetched[1] == []


def test_there_is_always_a_shortcut(window):
    show(window, GENERAL, hotkey="ctrl+space")
    page, said = window.general, []
    page.hotkey_chosen.connect(said.append)

    page.hotkey.clear()
    page.hotkey.editingFinished.emit()

    assert said == [] and page.hotkey.keySequence() == shortcut_keys("ctrl+space")


def test_the_general_page_shows_the_settings_and_reports_what_the_user_changes(window):
    acting = {"mode": protocol.MODE_DRIVE, "drive_consent": True}
    show(window, GENERAL, hotkey="ctrl+win+f", display=2, listening=True, wake_word="computer", **acting)
    page, said = window.general, []
    for signal in (page.hotkey_chosen, page.wake_word_chosen, page.listening_chosen, page.transcript_chosen):
        signal.connect(said.append)
    shown = page.mode.currentData(), page.display.currentData()
    page.hotkey.editingFinished.emit()  # clicked into and left again: the same keys, whatever their order

    page.hotkey.setKeySequence(shortcut_keys("ctrl+alt+space"))
    page.hotkey.editingFinished.emit()
    page.wake_word.setText("Hey PC")
    page.wake_word.editingFinished.emit()
    page.wake_word.setText("x")
    page.wake_word.editingFinished.emit()
    page.listening.click()
    page.transcript.click()

    assert shown == (protocol.MODE_DRIVE, 2)
    assert said == ["ctrl+alt+space", "hey pc", False, True] and "4 to 24 letters" in page.wake_note.text()
