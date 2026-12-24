import pytest
from systems import on_windows

from freefall_win import protocol, settings


def test_defaults_are_the_safe_ones():
    s = settings.Settings()

    assert s.mode == protocol.MODE_DRY_RUN and s.drive_consent is False and s.accepted_planners == ()


def test_drive_without_consent_falls_back_to_dry_run():
    assert settings.Settings(mode=protocol.MODE_DRIVE).effective_mode == protocol.MODE_DRY_RUN
    assert settings.Settings(mode=protocol.MODE_DRIVE, drive_consent=True).effective_mode == protocol.MODE_DRIVE


def test_invalid_values_in_the_file_fall_back_to_defaults():
    s = settings.from_mapping(
        {
            "planner": "gpt",
            "mode": "background",
            "display": -3,
            "drive_consent": "yes",
            "accepted_planners": ["x", "claude"],
        }
    )

    assert s.planner == settings.PLANNER_CODEX and s.mode == protocol.MODE_DRY_RUN and s.display == 0
    assert s.drive_consent is False and s.accepted_planners == ("claude",)


def test_a_file_that_is_not_an_object_gives_defaults():
    assert settings.from_mapping([1, 2]) == settings.Settings()


def test_save_then_load_round_trips(tmp_path):
    path = tmp_path / "nested" / "settings.json"
    wanted = settings.Settings(planner=settings.PLANNER_CLAUDE, display=2, accepted_planners=("claude",))

    settings.save(wanted, path)

    assert settings.load(path) == wanted


def test_a_missing_or_broken_file_loads_defaults(tmp_path):
    broken = tmp_path / "settings.json"
    broken.write_text("{not json", encoding="utf-8")

    assert settings.load(tmp_path / "absent.json") == settings.Settings()
    assert settings.load(broken) == settings.Settings()


def test_a_file_saved_in_another_encoding_loads_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes('{"wake_word": "héro"}'.encode("latin-1"))

    assert settings.load(path) == settings.Settings()


def test_with_returns_a_changed_copy_and_leaves_the_original():
    original = settings.Settings()

    changed = original.with_(display=2)

    assert changed.display == 2 and original.display == 0


def test_the_claude_planner_gives_the_brain_no_hosted_model():
    assert settings.BRAIN_PROVIDERS[settings.PLANNER_CLAUDE].startswith("fake:")


@pytest.mark.parametrize("name", ["sonnet", "claude-opus-5-5", "opus[1m]", "us.anthropic.claude-sonnet-5-5:0"])
def test_real_model_names_are_accepted(name):
    assert settings.from_mapping({"claude_model": name}).claude_model == name


@pytest.mark.parametrize("name", ['x" & calc & "', "a b", "", "x" * 65, "sonnet;rm", 7, None])
def test_anything_else_as_a_model_name_falls_back_to_the_default(name):
    assert settings.from_mapping({"claude_model": name}).claude_model == settings.DEFAULT_CLAUDE_MODEL


@on_windows
def test_logs_go_to_the_local_folder_not_the_roaming_one(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))

    assert settings.log_dir() == tmp_path / "Local" / "Freefall" / "logs"
    monkeypatch.delenv("LOCALAPPDATA")
    assert settings.log_dir() == settings.data_dir() / "logs"


def test_asking_before_risky_steps_is_on_unless_the_file_turns_it_off():
    assert settings.from_mapping({}).confirmations is True
    assert settings.from_mapping({"confirmations": "no"}).confirmations is True
    assert settings.from_mapping({"confirmations": False}).confirmations is False


def test_the_transcript_is_off_unless_the_file_turns_it_on():
    assert settings.from_mapping({}).transcript is False
    assert settings.from_mapping({"transcript": 1}).transcript is False
    assert settings.from_mapping({"transcript": True}).transcript is True


def test_all_displays_is_a_display_choice_and_anything_lower_is_not():
    assert settings.from_mapping({"display": -1}).display == settings.DISPLAY_ALL
    assert settings.from_mapping({"display": -2}).display == 0


def test_always_listening_is_off_unless_the_file_turns_it_on():
    assert settings.Settings().listening is False and settings.from_mapping({"listening": "yes"}).listening is False
    assert settings.from_mapping({"listening": True}).listening is True


@pytest.mark.parametrize(
    ("written", "used"),
    [
        ("Jarvis", "jarvis"),
        ("", ""),
        ("hey computer", "hey computer"),
        ("fr33", "freefall"),
        ("a", "freefall"),  # too short: half of what anyone says would start with it
        (7, "freefall"),
    ],
)
def test_the_wake_word_is_letters_only_and_may_be_empty(written, used):
    assert settings.from_mapping({"wake_word": written}).wake_word == used


def test_without_a_wake_word_act_mode_still_wants_the_default_one():
    watching = settings.Settings(wake_word="")
    acting = watching.with_(mode=protocol.MODE_DRIVE, drive_consent=True)

    assert watching.effective_wake_word == "" and acting.effective_wake_word == settings.DEFAULT_WAKE_WORD
    assert acting.with_(wake_word="jarvis").effective_wake_word == "jarvis"


def test_updates_come_by_themselves_unless_the_file_turns_that_off():
    assert settings.from_mapping({}).auto_update is True and settings.from_mapping({"auto_update": 0}).auto_update
    assert settings.from_mapping({"auto_update": False}).auto_update is False


@pytest.mark.parametrize("nonsense", ["anvil", "", None, 7, ["arrow"], {"arrow": 1}])
def test_a_pointer_nobody_can_draw_becomes_the_parachute(nonsense):
    read = settings.from_mapping({"pointer": nonsense, "pointer_colour": nonsense})
    kept = settings.from_mapping({"pointer": "dot", "pointer_colour": "pink"})

    assert (read.pointer, read.pointer_colour) == ("parachute", "white")
    assert (kept.pointer, kept.pointer_colour) == ("dot", "pink")


def test_a_model_picked_for_a_planner_is_kept_and_a_default_is_not_written_down():
    start = settings.Settings(api_models={"openrouter": "a/b"})

    other = start.planning_with("gemini", "gemini-helium")
    back = other.planning_with("gemini", "gemini-4-hydrogen")

    assert other.brain_provider == "gemini:gemini-helium" and other.api_models["openrouter"] == "a/b"
    assert back.brain_provider == "gemini:gemini-4-hydrogen" and back.api_models == {"openrouter": "a/b"}
    assert start.planning_with("claude", "opus").claude_model == "opus" and start.planning_with("codex", "") == start


@pytest.mark.parametrize("name", ["", "two words", "a & b", "--flag"])
def test_what_is_no_model_name_changes_only_the_planner(name):
    new = settings.Settings().planning_with("gemini", name)

    assert (new.planner, new.api_models) == ("gemini", {})


@pytest.mark.parametrize("name", ["--dangerously-skip-permissions", "-p", ""])
def test_a_model_for_claude_code_is_never_an_option_on_its_command_line(name):
    assert not settings.is_model_name(name) and settings.is_model_name("opus[1m]")
