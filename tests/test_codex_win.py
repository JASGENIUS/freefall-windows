"""The Windows check on the Codex CLI, put into upstream's ChatGPT planner without changing its files."""

import importlib
import types

import pytest
from freefall.providers import chatgpt

from freefall_win import brain, codex_win


@pytest.fixture
def planner():
    """Upstream's module with the checks in place, and as it was afterwards."""
    codex_win.apply(chatgpt)
    yield chatgpt
    importlib.reload(chatgpt)


@pytest.fixture
def trust(monkeypatch):
    """Who may change what, decided by the test: nobody else, unless a path is added."""
    rules = types.SimpleNamespace(others=set(), sandbox=set(), signed=set())

    def safe(path, *, allow_capabilities=False):
        return path not in rules.others and (allow_capabilities or path not in rules.sandbox)

    monkeypatch.setattr(codex_win.trust_win, "available", lambda: True)
    monkeypatch.setattr(codex_win.trust_win, "safe_owner", safe)
    monkeypatch.setattr(codex_win.trust_win, "signed_by", lambda path, _publishers: path in rules.signed)
    return rules


def install(folder, name="codex.exe"):
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / name
    program.write_bytes(b"MZ")
    return program


def test_upstream_finds_codex_where_windows_installs_it(planner, trust, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    program = install(tmp_path / "Programs" / "OpenAI" / "Codex" / "bin")

    assert planner.find_codex(env={"PATH": ""}, home=tmp_path / "home") == str(program)


def test_a_program_or_folder_somebody_else_can_change_is_refused(planner, trust, tmp_path):
    program = install(tmp_path / "bin")
    fine = planner.trusted_executable(program)
    trust.others = {program}
    changed_program = planner.trusted_executable(program)
    trust.others = {program.parent}

    assert fine == str(program) and changed_program is None and planner.trusted_executable(program) is None


def test_where_a_sandbox_may_write_the_program_needs_openais_signature(planner, trust, tmp_path):
    program = install(tmp_path / "bin")
    trust.sandbox = {program.parent}
    unsigned = planner.trusted_executable(program)
    trust.signed = {program.resolve()}

    assert unsigned is None and planner.trusted_executable(program) == str(program)


@pytest.mark.parametrize("name", ["codex.cmd", "codex.bat", "codex.ps1"])
def test_a_script_is_never_run_as_codex(planner, trust, tmp_path, name):
    assert planner.trusted_executable(install(tmp_path / "bin", name)) is None


def test_nothing_is_found_when_the_check_cannot_be_made(planner, monkeypatch, tmp_path):
    monkeypatch.setattr(codex_win.trust_win, "available", lambda: False)

    assert "Choose another planner" in planner.ownership_issue()
    assert planner.find_codex(env={"PATH": str(tmp_path)}, home=tmp_path) is None


def test_codex_gets_the_profile_and_system_folders_but_no_keys(planner, trust, tmp_path):
    program = install(tmp_path / "bin")
    environ = {"USERPROFILE": "C:/me", "SYSTEMROOT": "C:/Windows", "OPENAI_API_KEY": "k", "ANTHROPIC_API_KEY": "k"}

    env = planner.child_env(str(program), environ, tmp_path)

    assert env["USERPROFILE"] == "C:/me" and env["SYSTEMROOT"] == "C:/Windows"
    assert not any("KEY" in name for name in env) and str(program.parent) in env["PATH"]


def test_a_newer_upstream_that_moved_a_check_is_refused():
    changed = types.ModuleType("chatgpt")
    changed._ENV_KEEP = set()

    with pytest.raises(RuntimeError, match="trusted_executable"):
        codex_win.apply(changed)


def test_the_brain_puts_the_checks_in_before_it_starts(monkeypatch):
    from freefall import cli

    seen = []
    monkeypatch.setattr(cli, "main", lambda: seen.append(chatgpt.trusted_executable))
    monkeypatch.setattr("sys.platform", "win32")

    try:
        assert brain.main() == 0 and seen == [codex_win.trusted_executable]
    finally:
        importlib.reload(chatgpt)
