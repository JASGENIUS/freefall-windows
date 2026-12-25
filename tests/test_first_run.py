"""Setting up on a new PC. Nothing here downloads, and the real settings and Start menu are never touched."""

import subprocess
import sys
import types

import pytest
from systems import on_windows

from freefall_win import first_run, settings, words

BIG, SMALL = first_run.MODELS


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """A PC with a settings folder of its own, no planner, no graphics card."""
    pc = types.SimpleNamespace(planners={"claude": None, "codex": None}, downloaded=[], fails=None, shortcuts=0)

    def install(name, _tell):
        if pc.fails:
            raise pc.fails
        pc.downloaded.append(name)

    def shortcut():
        pc.shortcuts += 1
        return tmp_path / first_run.SHORTCUT

    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(first_run, "planners", lambda: pc.planners)
    monkeypatch.setattr(first_run, "install_speech", install)
    monkeypatch.setattr(first_run, "add_shortcut", shortcut)
    monkeypatch.setattr(first_run.mac_app, "install", shortcut)
    monkeypatch.setattr(first_run, "speech_installed", lambda name: name in pc.downloaded)
    monkeypatch.setattr(first_run, "recommended_speech", lambda: SMALL)
    return pc


def test_a_new_pc_starts_with_the_planner_it_has(pc):
    pc.planners = {"claude": r"C:\claude.exe", "codex": None}

    assert first_run.main(["--speech", SMALL]) == 0

    chosen = settings.load()
    assert (chosen.planner, chosen.speech_model) == ("claude", SMALL) and pc.downloaded == [SMALL]
    assert chosen.mode == "dry-run" and chosen.drive_consent is False and pc.shortcuts == 1


def test_running_it_again_keeps_what_the_user_chose(pc):
    pc.planners = {"claude": r"C:\claude.exe", "codex": None}
    settings.save(settings.Settings(planner="codex", hotkey="ctrl+alt+f", speech_model=BIG))

    first_run.main(["--speech", "none", "--no-shortcut"])

    chosen = settings.load()
    assert (chosen.planner, chosen.hotkey, chosen.speech_model) == ("codex", "ctrl+alt+f", BIG)
    assert pc.downloaded == [] and pc.shortcuts == 0


def test_no_planner_says_what_to_install(pc, capsys):
    first_run.main(["--speech", "none"])

    said = capsys.readouterr().out
    assert "Claude Code: not found" in said and "https://claude.com/claude-code" in said


def test_a_failed_download_is_said_and_leaves_the_settings_alone(pc, capsys):
    from freefall.audio.local_speech import LocalSpeechError

    pc.fails = LocalSpeechError("Check your connection and try again.")

    assert first_run.main(["--speech", BIG]) == 1
    assert "Check your connection" in capsys.readouterr().out and not settings.settings_path().exists()


@on_windows
@pytest.mark.parametrize(
    ("card", "directml", "best"),
    [(8 * 1024**3, True, BIG), (8 * 1024**3, False, SMALL), (2 * 1024**3, True, SMALL), (0, True, SMALL)],
)
def test_the_big_speech_model_is_for_a_big_enough_card(monkeypatch, card, directml, best):
    monkeypatch.setattr(first_run, "card_bytes", lambda: card)
    monkeypatch.setattr(first_run.gpu_speech, "card_available", lambda: directml)

    assert first_run.recommended_speech() == best


@pytest.mark.parametrize(("typed", "chosen"), [([""], SMALL), (["2"], BIG), (["9", "x", "3"], "none")])
def test_choosing_the_speech_model(monkeypatch, typed, chosen):
    monkeypatch.setattr(first_run, "recommended_speech", lambda: SMALL)
    answers, said = iter(typed), []

    assert first_run.choose_speech(lambda _question: next(answers), said.append) == chosen
    assert first_run.MODELS[SMALL] in said[1] and "(recommended)" in said[1] and first_run.MODELS[BIG] in said[2]


def test_a_model_that_is_there_is_not_downloaded_again(monkeypatch):
    from freefall.audio import local_speech

    monkeypatch.setattr(local_speech, "installed", lambda _name: True)
    monkeypatch.setattr(local_speech, "install", lambda *_a: pytest.fail("downloaded"))
    said = []

    first_run.install_speech(SMALL, said.append)

    assert said == [f"{SMALL} is already here."]


def test_a_download_says_how_far_it_is(monkeypatch):
    from freefall.audio import local_speech

    monkeypatch.setattr(local_speech, "installed", lambda _name: False)
    monkeypatch.setattr(local_speech, "install", lambda _n, progress: [progress(k / 100) for k in range(101)])
    said = []

    first_run.install_speech(SMALL, said.append)

    assert len(said) == 22 and said[-1] == "  100%"


@on_windows
def test_the_shortcut_opens_the_app(tmp_path):
    from win32com.client import Dispatch

    link = first_run.add_shortcut(tmp_path)

    made = Dispatch("WScript.Shell").CreateShortcut(str(link))
    assert made.TargetPath.endswith("freefall-win.exe") and made.IconLocation.split(",")[0].endswith("freefall.ico")


# ------------------------------------------------------------------ run by an agent
def test_an_agent_can_look_without_changing_anything(pc, capsys):
    pc.planners = {"claude": r"C:\claude.exe", "codex": None}

    assert first_run.main(["--check"]) == 0

    said = capsys.readouterr().out
    assert r"C:\claude.exe" in said and f"{SMALL}: not installed, recommended for this {words.COMPUTER}" in said
    assert not settings.settings_path().exists() and pc.downloaded == [] and pc.shortcuts == 0


def test_the_check_fails_without_a_planner(pc):
    assert first_run.main(["--check"]) == 1


def test_an_agent_can_take_the_recommended_model(pc):
    assert first_run.main(["--speech", "recommended"]) == 0

    assert pc.downloaded == [SMALL] and settings.load().speech_model == SMALL


def test_with_nobody_at_the_keyboard_it_says_what_to_type_and_changes_nothing(pc, monkeypatch, capsys):
    def nobody(_question):
        raise EOFError

    monkeypatch.setattr("builtins.input", nobody)

    assert first_run.main([]) == 2

    assert "--speech" in capsys.readouterr().out
    assert not settings.settings_path().exists() and pc.shortcuts == 0


# ------------------------------------------------------------------ API keys
def test_the_check_counts_an_api_key_as_something_to_plan_with(pc, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", "made-up-key-0123456789")

    assert first_run.main(["--check"]) == 0

    said = capsys.readouterr().out
    assert f"Gemini: API key in the {words.VARIABLE} GEMINI_API_KEY" in said and "made-up-key" not in said


def test_setup_starts_with_a_key_saved_for_freefall_but_not_with_one_that_was_just_there(pc, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "made-up-key-0123456789")
    first_run.main(["--speech", "none"])
    without = settings.load().planner
    settings.settings_path().unlink()
    first_run.api_keys.save("nvidia", "made-up-key-0123456789")
    first_run.main(["--speech", "none"])

    assert without == "codex" and settings.load().planner == "nvidia"


@on_windows
def test_entering_a_key_in_a_terminal_keeps_it(pc, monkeypatch, capsys):
    monkeypatch.setattr(first_run, "at_a_terminal", lambda: True)
    typed = iter(["made-up-key-0123456789", "oops"])
    monkeypatch.setattr(first_run.getpass, "getpass", lambda _question: next(typed))

    assert first_run.main(["--key", "gemini"]) == 0 and first_run.main(["--key", "gemini"]) == 1

    said = capsys.readouterr().out
    assert first_run.api_keys.source("gemini") == "saved" and "people may read it" in said
    assert "made-up-key" not in said and not settings.settings_path().exists()


# On a Mac a key is only added in Freefall itself: the keychain asks when another program reads what one has saved.
ELSEWHERE = "On a Mac you add the key in Freefall" if words.IS_MAC else "Run this yourself"


@pytest.mark.parametrize("nobody", [subprocess.DEVNULL, subprocess.PIPE])
def test_asking_for_a_key_where_nobody_can_type_ends_at_once(nobody):
    code = "import sys; from freefall_win import first_run; sys.exit(first_run.main(['--key', 'gemini']))"

    run = subprocess.run(
        [sys.executable, "-c", code], stdin=nobody, capture_output=True, text=True, timeout=30, check=False
    )

    assert run.returncode == 2 and ELSEWHERE in run.stdout


def test_an_agent_cannot_enter_a_key(pc, monkeypatch, capsys):
    monkeypatch.setattr(first_run, "at_a_terminal", lambda: False)
    monkeypatch.setattr(first_run.getpass, "getpass", lambda _question: pytest.fail("asked"))

    assert first_run.main(["--key", "gemini"]) == 2
    assert ELSEWHERE in capsys.readouterr().out


def test_the_mac_speech_model_comes_from_a_version_that_is_still_there(monkeypatch):
    """Upstream's version of it was taken off Hugging Face. The files are the same, by upstream's own hashes."""
    from freefall.audio import local_speech

    model, asked = settings.MAC_SPEECH, []
    before = local_speech.MODELS[model]
    monkeypatch.setitem(local_speech.MODELS, model, before)
    monkeypatch.setattr(first_run, "speech_installed", lambda _name: False)
    monkeypatch.setattr(local_speech, "install", lambda name, _progress: asked.append(local_speech.MODELS[name]))

    first_run.install_speech(model, lambda _line: None)

    assert asked[0].revision == first_run.MOVED[before.revision] and asked[0].files == before.files
