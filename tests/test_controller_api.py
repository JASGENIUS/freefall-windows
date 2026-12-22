"""The controller with a planner that needs an API key. No real key is read: `keys` stands in for the store."""

import pytest
import test_controller
from PySide6.QtWidgets import QInputDialog, QLabel, QLineEdit
from test_controller import ACCEPTED, FakeRunner, brains, card, make, say, wait_until

from freefall_win import api_keys, events, settings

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

    assert "Gemini" in card(ctl)[1] and "API keys" in card(ctl)[1] and "tray menu" in card(ctl)[1]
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

    ctl.tray._keys["gemini"].trigger()
    after = api_keys.look_up("gemini")[0]
    ctl.tray._keys["gemini"].trigger()

    assert after == "another-made-up-key" and api_keys.source("gemini") == "" and world.restarts == [True, True]


def test_a_key_for_another_service_is_saved_and_says_how_to_use_it(world, monkeypatch):
    typing(monkeypatch, SECRET, "")
    ctl = make(world, monkeypatch)

    ctl.tray._keys["nvidia"].trigger()
    saved = card(ctl)
    ctl.tray._keys["nvidia"].trigger()

    assert saved[0] == "Key saved" and "NVIDIA NIM" in saved[1] and card(ctl)[0] == "Key removed"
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

    ctl.tray._keys["gemini"].trigger()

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

    ctl.tray._keys["gemini"].trigger()

    assert credentials == {} and world.restarts == []
