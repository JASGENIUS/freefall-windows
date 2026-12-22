import sys

import pytest

from freefall_win import brainproc

LISTEN = (
    "import socket,sys,time; s=socket.socket(); s.bind(('127.0.0.1', int(sys.argv[1]))); s.listen(); time.sleep(60)"
)
DIE = "import sys; print('provider refused: not signed in'); sys.exit(3)"


def stand_in(monkeypatch, script):
    monkeypatch.setattr(brainproc, "serve_command", lambda python, port, _spec: [python, "-c", script, str(port)])


def test_start_returns_once_the_brain_listens_and_stop_ends_it(monkeypatch, tmp_path):
    stand_in(monkeypatch, LISTEN)

    handle = brainproc.start(brainproc.BrainSpec("fake:demo"), tmp_path, python=sys.executable)
    try:
        assert handle.url == f"ws://127.0.0.1:{handle.port}/v1/session"
        assert len(handle.owner_token) >= 32 and handle.process.poll() is None
    finally:
        brainproc.stop(handle)

    assert handle.process.poll() is not None
    brainproc.stop(handle)  # stopping a stopped brain is harmless


def test_a_brain_that_exits_while_starting_is_reported_with_its_last_words(monkeypatch, tmp_path):
    stand_in(monkeypatch, DIE)

    with pytest.raises(brainproc.BrainError, match="not signed in"):
        brainproc.start(brainproc.BrainSpec("chatgpt:"), tmp_path, python=sys.executable)


def test_a_missing_python_is_reported(tmp_path):
    with pytest.raises(brainproc.BrainError, match="could not start"):
        brainproc.start(brainproc.BrainSpec("fake:demo"), tmp_path, python=str(tmp_path / "no-such-python.exe"))


def test_children_get_the_console_python_when_the_app_runs_windowless(monkeypatch, tmp_path):
    (tmp_path / "python.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "pythonw.exe"))

    assert brainproc.python_executable() == str(tmp_path / "python.exe")


def test_stt_is_passed_to_the_brain_when_named():
    argv = brainproc.serve_command("py", 1, brainproc.BrainSpec("fake:demo", stt="local:whisper:small"))

    assert argv[-2:] == ["--stt", "local:whisper:small"]


PARENT = (
    "import subprocess,sys,time; "
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
    "print(child.pid, flush=True); time.sleep(60)"
)


def process_exists(pid: int) -> bool:
    import ctypes

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259  # STILL_ACTIVE


@pytest.mark.skipif(sys.platform != "win32", reason="the launcher-and-child shape is a Windows concern")
def test_stopping_a_launcher_also_stops_the_program_it_started():
    import subprocess

    parent = subprocess.Popen([sys.executable, "-c", PARENT], stdout=subprocess.PIPE, text=True)
    child_pid = int(parent.stdout.readline())
    assert process_exists(child_pid)

    brainproc.stop_process(parent)

    assert parent.poll() is not None and not process_exists(child_pid)


def test_stopping_a_brain_removes_the_control_token_it_left(monkeypatch, tmp_path):
    stand_in(monkeypatch, LISTEN)
    monkeypatch.setattr(brainproc.Path, "home", lambda: tmp_path)
    handle = brainproc.start(brainproc.BrainSpec("fake:demo"), tmp_path / "logs", python=sys.executable)
    left_behind = brainproc.control_file(handle.port)
    left_behind.parent.mkdir()
    left_behind.write_text('{"token": "t"}', encoding="utf-8")

    brainproc.stop(handle)

    assert left_behind.parent == tmp_path / ".freefall" and not left_behind.exists()
