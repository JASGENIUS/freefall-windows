"""API keys and the services they belong to. Every key here is made up."""

import json
import sys
import uuid

import pytest
from systems import on_windows

from freefall_win import api_keys, brainproc, report, settings
from freefall_win.api_providers import API_PROVIDERS, is_model_name

KEY = "made-up-key-0123456789"
NVIDIA_KEY = "nvapi-made-up-0123456789"


def test_a_key_is_kept_and_forgotten(credentials):
    api_keys.save("gemini", f"  {KEY}\n")
    kept = api_keys.look_up("gemini")
    api_keys.remove("gemini")
    api_keys.remove("gemini")  # nothing there any more: harmless

    assert kept == (KEY, api_keys.SAVED) and api_keys.look_up("gemini") == ("", "") and credentials == {}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_windows_itself_gives_the_same_key_back(monkeypatch):
    monkeypatch.delitem(sys.modules, "win32cred")
    monkeypatch.setattr(api_keys, "TARGET", f"Freefall test {uuid.uuid4()}: {{}}")
    try:
        api_keys.save("gemini", KEY)
        assert api_keys.look_up("gemini") == (KEY, api_keys.SAVED)
    finally:
        api_keys.remove("gemini")
    assert api_keys.source("gemini") == ""


def test_a_saved_key_comes_before_the_one_in_windows(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "the-one-in-windows-0123")
    before = api_keys.source("gemini")
    api_keys.save("gemini", KEY)

    assert before == api_keys.FROM_SYSTEM and api_keys.look_up("gemini") == (KEY, api_keys.SAVED)


@pytest.mark.parametrize("typed", ["", "short", "two words in here, no key", "x" * 513, "key-with-a\x16-in-it-0123"])
def test_what_is_no_key_is_not_kept(typed, credentials):
    with pytest.raises(api_keys.KeyProblem) as refused:
        api_keys.save("gemini", typed)

    assert credentials == {} and (not typed or typed not in str(refused.value))


def test_a_key_of_another_company_is_never_sent_to_this_one(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", NVIDIA_KEY)

    with pytest.raises(api_keys.KeyProblem, match="NVIDIA NIM, not for OpenAI API"):
        api_keys.save("openai", NVIDIA_KEY)
    assert api_keys.source("openai") == ""


@on_windows
def test_windows_refusing_to_save_is_said_without_the_key(monkeypatch):
    import pywintypes

    def refuse(*_args):
        raise pywintypes.error(5, "CredWrite", "Access is denied.")

    monkeypatch.setattr(sys.modules["win32cred"], "CredWrite", refuse)

    with pytest.raises(api_keys.KeyProblem, match="Access is denied") as refused:
        api_keys.save("gemini", KEY)
    assert KEY not in str(refused.value)


# ------------------------------------------------------------------ the services
@pytest.mark.parametrize("provider", API_PROVIDERS.values(), ids=lambda p: p.name)
def test_every_service_is_complete(provider):
    assert provider.key_env.endswith("_KEY") and provider.key_page.startswith("https://") and provider.terms
    assert provider.models and all(map(is_model_name, provider.models))
    assert settings.PLANNER_NAMES[provider.name] == provider.title


@pytest.mark.parametrize("name", ["a b", "../../secret", "x?key=1", "a/b/c/d", "", None, "m" * 129, 'x" & calc'])
def test_what_is_no_model_name_falls_back_to_the_default(name):
    chosen = settings.from_mapping({"planner": "gemini", "api_models": {"gemini": name}})

    assert chosen.brain_provider == "gemini:gemini-4-hydrogen"


def test_the_users_model_is_used_and_survives_saving(tmp_path):
    chosen = settings.Settings(planner="openrouter", api_models={"openrouter": "google/gemma-4-31b-it:free"})
    settings.save(chosen, tmp_path / "s.json")

    assert settings.load(tmp_path / "s.json") == chosen
    assert chosen.brain_provider == "openrouter:google/gemma-4-31b-it:free"
    assert "key" not in " ".join(json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))).replace("hotkey", "")


def test_api_models_that_are_no_table_are_ignored():
    assert settings.from_mapping({"api_models": ["gemini"]}).api_models == {}
    assert settings.from_mapping({"api_models": {"unknown": "m"}}).api_models == {}


def test_the_brain_gets_the_one_key_it_needs_and_no_other():
    environ = {"GEMINI_API_KEY": "the-users-own", "OPENAI_API_KEY": "x", "PATH": "p"}
    spec = brainproc.BrainSpec("gemini:m", key_env="GEMINI_API_KEY", key=KEY)

    env = brainproc.child_environment(environ, "tok", 1, spec)

    assert env["GEMINI_API_KEY"] == KEY and "OPENAI_API_KEY" not in env
    assert KEY not in repr(spec) and KEY not in " ".join(brainproc.serve_command("py", 1, spec))


# ------------------------------------------------------------------ what the user is told
def test_the_first_question_says_who_gets_the_screen_and_what_becomes_of_it():
    asked = report.recipient_question("gemini")

    assert "Google" in asked and "people may read it" in asked and "Go ahead?" in asked
    assert "personal information" in report.recipient_question("nvidia")
    assert "billed" in report.recipient_question("openrouter") and "billed" not in report.recipient_question("claude")


def test_the_key_question_says_what_is_there_already():
    assert "leave this empty to remove it" in report.key_question("gemini", api_keys.SAVED)
    assert "GEMINI_API_KEY" in report.key_question("gemini", api_keys.FROM_SYSTEM)
    none = report.key_question("gemini", "")
    assert "Paste your key." in none and '<a href="https://aistudio.google.com/apikey">' in none
