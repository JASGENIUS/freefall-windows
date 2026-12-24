"""The controller with a planner that needs an API key. No real key is read: `keys` stands in for the store."""

import pytest
import test_controller
from PySide6.QtWidgets import QInputDialog, QLabel, QLineEdit, QMessageBox
from test_controller import ACCEPTED, FakeRunner, brains, card, make, say, wait_until

from freefall_win import api_keys, events, model_lists, protocol, settings, words
from freefall_win.model_lists import Model
from freefall_win.system import desk

world = test_controller.world  # the fixture

SECRET = "test-key-that-is-not-real"
WITH_GEMINI = ACCEPTED.with_(planner="gemini", accepted_planners=("gemini",))


@pytest.fixture
def keys(monkeypatch):
    saved = {}
    monkeypatch.setattr(api_keys, "look_up", lambda name: (saved[name], api_keys.SAVED) if name in saved else ("", ""))
    return saved


def test_a_planner_with_an_api_key_starts_the_brain_with_its_model_and_key(world, keys, monkeypatch):
    keys.update(gemini=SECRET, openai="another-key-nobody-asked-for")
    started = brains(monkeypatch)
    ctl = make(world, monkeypatch, WITH_GEMINI, connected=False, real_restart=True)

    ctl._restart(new_brain=True)
    assert wait_until(lambda: ctl._runner is not None)

    spec = started[0].spec
    assert (spec.provider, spec.key_env, spec.key) == ("gemini:gemini-4-hydrogen", "GEMINI_API_KEY", SECRET)
    assert ctl._runner.cfg.resumes is False and SECRET not in repr(spec)


@pytest.mark.parametrize(("planner", "provider"), [("codex", "chatgpt:"), ("claude", "fake:demo")])
def test_a_subscription_starts_the_brain_without_any_key(world, keys, monkeypatch, planner, provider):
    keys.update(openai=SECRET, anthropic=SECRET)
    started = brains(monkeypatch)
    ctl = make(world, monkeypatch, ACCEPTED.with_(planner=planner), connected=False, real_restart=True)

    ctl._restart(new_brain=True)
    assert wait_until(lambda: ctl._runner is not None)

    spec = started[0].spec
    assert (spec.provider, spec.key_env, spec.key) == (provider, "", "")


def test_without_a_key_no_brain_starts_and_the_card_says_where_to_add_one(world, keys, monkeypatch):
    started = brains(monkeypatch)
    ctl = make(world, monkeypatch, WITH_GEMINI, connected=False, real_restart=True)

    ctl._restart(new_brain=True)
    assert wait_until(lambda: card(ctl)[0] == "Problem")

    assert "Gemini" in card(ctl)[1] and "settings" in card(ctl)[1] and words.MENU in card(ctl)[1]
    assert started == [] and FakeRunner.made == []


def test_a_request_without_a_key_repeats_what_is_missing_and_asks_for_no_consent(world, keys, monkeypatch):
    brains(monkeypatch)
    first_time = settings.Settings(planner="gemini")
    ctl = make(world, monkeypatch, first_time, connected=False, real_restart=True)
    ctl._restart(new_brain=True)
    assert wait_until(lambda: card(ctl)[0] == "Problem")
    said = card(ctl)
    ctl.hud.clear()

    ctl.submit("open notepad")

    assert card(ctl) == said and world.asked == [] and not ctl._busy


def test_a_request_after_a_failed_start_says_why_it_failed(world, monkeypatch):
    brains(monkeypatch, fail="The Freefall brain stopped while starting.\nnot signed in")
    ctl = make(world, monkeypatch, connected=False, real_restart=True)
    ctl._restart(new_brain=True)
    assert wait_until(lambda: card(ctl)[0] == "Problem")
    ctl.hud.clear()

    ctl.submit("open notepad")

    assert card(ctl)[0] == "Problem" and "not signed in" in card(ctl)[1]


def test_a_request_after_the_brain_went_away_points_at_restart(world, monkeypatch):
    ctl = make(world, monkeypatch)
    say(ctl, events.CLOSED, "The brain closed the session: going away")
    ctl.hud.clear()

    ctl.submit("open notepad")

    assert card(ctl)[0] == "Problem" and "going away" in card(ctl)[1] and "Restart" in card(ctl)[1]


def test_a_new_start_forgets_why_the_last_one_failed(world, keys, monkeypatch):
    brains(monkeypatch)
    ctl = make(world, monkeypatch, WITH_GEMINI, connected=False, real_restart=True)
    ctl._restart(new_brain=True)
    assert wait_until(lambda: card(ctl)[0] == "Problem")
    keys["gemini"] = SECRET

    ctl._restart(new_brain=True)
    ctl.submit("open notepad")
    while_starting = card(ctl)[0]
    assert wait_until(lambda: ctl._runner is not None)
    say(ctl, events.CONNECTED, "gemini:gemini-4-hydrogen")
    ctl.submit("open notepad")

    assert while_starting == "Starting" and ("submit", "open notepad") in ctl._runner.calls


def test_one_failed_call_does_not_keep_later_requests_out(world, monkeypatch):
    ctl = make(world, monkeypatch)
    say(ctl, events.ERROR, "RuntimeError: something odd", code="client")

    ctl.submit("open notepad")

    assert ("submit", "open notepad") in ctl._runner.calls and ctl._busy


# ------------------------------------------------------------------ choosing a service, entering a key
def typing(monkeypatch, *answers):
    """The key question is answered with these, in order. None: the user closed it."""
    asked, left = [], list(answers)

    def answer(_self, name, source):
        asked.append((name, source))
        return left.pop(0)

    monkeypatch.setattr(test_controller.Controller, "_ask_key", answer)
    monkeypatch.setattr(model_lists, "fetch", lambda _service: ())  # the settings open after a first key
    return asked


def test_picking_a_service_without_a_key_asks_for_it_and_then_uses_it(world, monkeypatch):
    asked = typing(monkeypatch, SECRET)
    ctl = make(world, monkeypatch)

    ctl.tray.planner_chosen.emit("gemini")

    assert asked == [("gemini", "")] and api_keys.look_up("gemini") == (SECRET, api_keys.SAVED)
    assert ctl.settings.planner == "gemini" and world.restarts == [True]
    assert SECRET not in str(world.saved)


@pytest.mark.parametrize("answer", [None, "", "no key at all"])
def test_without_a_key_the_old_planner_stays(world, monkeypatch, answer):
    typing(monkeypatch, answer)
    ctl = make(world, monkeypatch)

    ctl.tray.planner_chosen.emit("gemini")

    assert ctl.settings.planner == "codex" and world.restarts == [] and ctl.tray._planners["codex"].isChecked()


def test_a_key_already_in_windows_is_used_without_asking(world, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    asked = typing(monkeypatch)
    ctl = make(world, monkeypatch)

    ctl.tray.planner_chosen.emit("gemini")

    assert asked == [] and ctl.settings.planner == "gemini"


def test_a_new_key_for_the_planner_in_use_restarts_it_and_an_empty_answer_removes_it(world, monkeypatch):
    api_keys.save("gemini", SECRET)
    typing(monkeypatch, "another-made-up-key", "")
    ctl = make(world, monkeypatch, WITH_GEMINI)

    ctl.window.planner.key_requested.emit("gemini")
    after = api_keys.look_up("gemini")[0]
    ctl.window.planner.key_requested.emit("gemini")

    assert after == "another-made-up-key" and api_keys.source("gemini") == "" and world.restarts == [True, True]


def test_a_key_for_another_service_is_saved_and_can_be_removed_again(world, monkeypatch):
    typing(monkeypatch, SECRET)
    ctl = make(world, monkeypatch)

    ctl.window.planner.key_requested.emit("nvidia")
    saved = api_keys.source("nvidia")
    ctl.window.planner.key_removed.emit("nvidia")

    assert saved == api_keys.SAVED and api_keys.source("nvidia") == "" and card(ctl)[0] == "Key removed"
    assert world.restarts == [] and ctl.settings.planner == "codex"


def test_the_chip_goes_round_the_planners_that_are_set_up(world, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)  # not put there for Freefall: the chip does not land on it
    api_keys.save("nvidia", SECRET)
    ctl = make(world, monkeypatch)
    went = []

    for _ in range(3):
        ctl._toggle_planner()
        went.append(ctl.settings.planner)

    assert went == ["claude", "nvidia", "codex"]


def test_picking_a_service_does_not_say_to_pick_it(world, monkeypatch):
    typing(monkeypatch, SECRET)
    ctl = make(world, monkeypatch)
    said = []
    monkeypatch.setattr(ctl, "_notice", lambda *args, **_kw: said.append(args))

    ctl.tray.planner_chosen.emit("gemini")

    assert said == [] and ctl.settings.planner == "gemini"


def test_removing_a_key_says_when_windows_still_has_one(world, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "another-one-in-windows")
    api_keys.save("gemini", SECRET)
    typing(monkeypatch, "")
    ctl = make(world, monkeypatch, WITH_GEMINI)

    ctl.window.planner.key_requested.emit("gemini")

    assert card(ctl)[0] == "Key removed" and "GEMINI_API_KEY" in card(ctl)[1] and world.restarts == [True]


def test_the_key_is_typed_as_dots_and_the_window_forgets_it(world, monkeypatch):
    windows = []

    def answer(dialog):
        windows.append(dialog)
        dialog.setTextValue(SECRET)
        return True

    monkeypatch.setattr(QInputDialog, "exec", answer)
    ctl = make(world, monkeypatch)

    assert ctl._ask_key("gemini", "") == SECRET
    window = windows[0]
    assert window.textEchoMode() == QLineEdit.EchoMode.Password and window.textValue() == ""
    assert window.findChild(QLabel).openExternalLinks() and "aistudio.google.com" in window.labelText()


def test_closing_the_key_window_changes_nothing(world, monkeypatch, credentials):
    monkeypatch.setattr(QInputDialog, "exec", lambda _dialog: False)
    ctl = make(world, monkeypatch)

    ctl.window.planner.key_requested.emit("gemini")

    assert credentials == {} and world.restarts == []


# ------------------------------------------------------------------ the settings window
@pytest.fixture
def lists(monkeypatch):
    """The services answer with these models, and are asked once for each time a list is needed."""
    asked = []

    def fetch(service):
        asked.append(service)
        return (Model("gemini-4-hydrogen", "Gemini 4 Hydrogen", None), Model("gemini-9-new", "Gemini 9 New", None))

    monkeypatch.setattr(model_lists, "fetch", fetch)
    return asked


def names(page):
    rows = [page.models.topLevelItem(i) for i in range(page.models.topLevelItemCount())]
    return [row.data(0, 0x0100) for row in rows if row.data(0, 0x0100)]


def test_right_after_a_first_key_the_settings_open_where_its_models_are(world, monkeypatch, lists, qapp):
    services = model_lists.fetch
    typing(monkeypatch, SECRET)
    monkeypatch.setattr(model_lists, "fetch", services)
    ctl = make(world, monkeypatch)

    ctl.tray.planner_chosen.emit("gemini")
    assert wait_until(lambda: "gemini-9-new" in names(ctl.window.planner))

    assert ctl.window.isVisible() and ctl.window.page == "gemini" and lists == ["gemini"]
    assert ctl.window.planner.selected == "gemini-4-hydrogen" and ctl.window.planner.use_button.text() == "In use"
    ctl.window.hide()


def test_picking_a_model_saves_it_and_starts_the_brain_with_it(world, monkeypatch, lists, qapp):
    api_keys.save("gemini", SECRET)
    ctl = make(world, monkeypatch, WITH_GEMINI)
    ctl.tray.settings_action.trigger()
    page = ctl.window.planner
    assert wait_until(lambda: "gemini-9-new" in names(page))

    page._select("gemini-9-new")
    offered = page.use_button.text()
    page.use_button.click()

    assert offered == "Use this model" and ctl.settings.brain_provider == "gemini:gemini-9-new"
    assert world.saved[-1].api_models == {"gemini": "gemini-9-new"} and world.restarts == [True]
    assert page.use_button.text() == "In use" and not page.use_button.isEnabled()
    ctl.window.hide()


def test_another_claude_model_needs_no_new_brain(world, monkeypatch, lists):
    ctl = make(world, monkeypatch, ACCEPTED.with_(planner="claude"))

    ctl.window.planner.chosen.emit("claude", "opus")

    assert ctl.settings.claude_model == "opus" and world.restarts == []


def test_the_settings_are_never_open_beside_a_running_task(world, monkeypatch, lists):
    ctl = make(world, monkeypatch)
    ctl.open_settings()
    before = ctl.window.isVisible()

    ctl.submit("open notepad")
    during = ctl.window.isVisible()
    ctl.open_settings()

    assert (before, during, ctl.window.isVisible()) == (True, False, False) and ctl._busy
    assert ctl.hud.step.text().startswith("Settings open after")


def test_freefall_does_not_update_itself_while_the_settings_are_open(world, monkeypatch, lists):
    ctl = make(world, monkeypatch)
    closed = ctl._is_idle()
    ctl.open_settings()
    opened = ctl._is_idle()
    ctl.window.hide()

    assert (closed, opened) == (True, False)


def test_a_new_shortcut_works_at_once_and_one_that_is_taken_changes_nothing(world, monkeypatch):
    ctl = make(world, monkeypatch)
    general = ctl.window.general

    general.hotkey_chosen.emit("ctrl+alt+f")
    changed = ctl.settings.hotkey, ctl._hotkey_key
    world.hotkey_free = False
    general.hotkey_chosen.emit("ctrl+alt+g")
    taken = general.hotkey_note.text()
    general.hotkey_chosen.emit("ctrl+pgup")

    assert changed == ("ctrl+alt+f", desk.parse_hotkey("ctrl+alt+f")[1]) and ctl.settings.hotkey == "ctrl+alt+f"
    assert "already uses Ctrl+Alt+G" in taken and general.hotkey_note.text().startswith("Use Space")


def test_a_shortcut_that_people_type_with_is_refused(world, monkeypatch):
    ctl = make(world, monkeypatch)

    ctl.window.general.hotkey_chosen.emit("ctrl+c")

    assert ctl.settings.hotkey == "ctrl+space" and "used for other things" in ctl.window.general.hotkey_note.text()


def test_a_new_shortcut_is_listened_for_even_when_the_old_one_was_nonsense(world, monkeypatch):
    ctl = make(world, monkeypatch, ACCEPTED.with_(hotkey="nonsense"))
    listening = []
    monkeypatch.setattr(
        ctl, "app", type("App", (), {"installNativeEventFilter": lambda _self, f: listening.append(f)})()
    )

    ctl.window.general.hotkey_chosen.emit("ctrl+alt+f")

    assert listening == [ctl._hotkey_filter] and ctl.settings.hotkey == "ctrl+alt+f"


def test_no_task_starts_while_a_question_is_on_the_screen(world, monkeypatch, qapp):
    ctl = make(world, monkeypatch)
    box = QMessageBox()
    box.setModal(True)
    box.show()

    ctl.submit("open notepad")
    waited = ctl._busy, card(ctl)[1]
    box.hide()
    ctl.submit("open notepad")

    assert waited[0] is False and "Answer the question" in waited[1] and ctl._busy


def test_no_question_comes_up_while_a_task_runs(world, monkeypatch):
    typing(monkeypatch, "")
    api_keys.save("gemini", SECRET)
    world.answers = [True] * 5
    ctl = make(world, monkeypatch, WITH_GEMINI.with_(confirmations=True, drive_consent=False))
    ctl.submit("open notepad")

    ctl.tray.confirmations_chosen.emit(False)
    ctl.tray.mode_chosen.emit(protocol.MODE_DRIVE)
    ctl._change_key("gemini")

    assert world.asked == [] and ctl._busy and api_keys.source("gemini") == api_keys.SAVED
    assert ctl.settings.confirmations and ctl.settings.effective_mode == protocol.MODE_DRY_RUN
    assert ctl.tray.confirmations_action.isChecked()


def test_the_general_page_changes_what_the_tray_does_and_asks_the_same_questions(world, monkeypatch):
    world.answers = [False, True]
    ctl = make(world, monkeypatch, settings.Settings())
    general = ctl.window.general

    general.mode_chosen.emit(protocol.MODE_DRIVE)
    refused = general.mode.currentData()
    general.mode_chosen.emit(protocol.MODE_DRIVE)
    general.wake_word_chosen.emit("computer")
    general.transcript_chosen.emit(True)

    assert refused == protocol.MODE_DRY_RUN and general.mode.currentData() == protocol.MODE_DRIVE
    assert (ctl.settings.wake_word, ctl.settings.transcript) == ("computer", True) and len(world.asked) == 2


def test_the_pointer_picked_in_the_settings_is_the_one_on_the_screen_and_is_kept(world, monkeypatch):
    ctl = make(world, monkeypatch, ACCEPTED.with_(pointer="arrow"))
    ctl._show_settings()  # as at each start
    at_start = ctl.cursor.shape

    ctl.window.pointer.chosen.emit("dot", "green")

    assert at_start == "arrow" and (ctl.cursor.shape, ctl.cursor.colour) == ("dot", "green")
    assert world.saved[-1].pointer == "dot" and world.asked == []
