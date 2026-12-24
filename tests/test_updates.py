"""Finding a release, trying it out and handing over. GitHub, uv and the new version are stand-ins."""

import io
import json
import os
import subprocess
import sys
import threading
import urllib.error
from email.message import Message
from types import SimpleNamespace

import pytest

import freefall_win
from freefall_win import update_helper, updates
from freefall_win.updates import INSTALLED, OTHER, SOURCE, Install, UpdateError
from freefall_win.words import IS_MAC

FIND_UV = updates.find_uv  # the real one: conftest.py takes it away
GOES_ON = threading.Event()


def answer(monkeypatch, said):
    def ask(address):
        assert address == "https://api.github.com/repos/JASGENIUS/freefall-windows/releases/latest"
        if isinstance(said, Exception):
            raise said
        return said if isinstance(said, bytes) else json.dumps(said).encode()

    monkeypatch.setattr(updates, "_ask", ask)


def refused(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://api.github.com", code, "no", Message(), io.BytesIO())


# ------------------------------------------------------------------ versions
@pytest.mark.parametrize(
    ("version", "than", "newer"),
    [
        ("0.3.1", "0.3.0", True),
        ("0.10.0", "0.9.9", True),
        ("0.3.0", "0.3.0", False),
        ("0.2.9", "0.3.0", False),
        ("0.4.0-rc1", "0.3.0", False),
        ("1.2", "0.3.0", False),
        ("0.4.0", "", False),
    ],
)
def test_only_a_higher_plain_version_is_newer(version, than, newer):
    assert updates.is_newer(version, than) is newer


def test_the_version_on_disk_is_read_without_running_the_code(tmp_path):
    package = updates.find_install().folder
    (tmp_path / "__init__.py").write_text('raise SystemExit\n__version__ = "9.8.7"\n')

    assert updates.version_on_disk(package.parent / "freefall_win") == freefall_win.__version__
    assert updates.version_on_disk(tmp_path) == "9.8.7" and updates.version_on_disk(tmp_path / "no") == ""


# ------------------------------------------------------------------ GitHub
def test_the_newest_release_is_read_from_github(monkeypatch):
    answer(monkeypatch, {"tag_name": "v0.4.0", "zipball_url": "https://elsewhere.example/x.zip"})

    assert updates.latest() == "0.4.0"
    assert updates.source_of("0.4.0") == (
        "freefall-win @ https://github.com/JASGENIUS/freefall-windows/archive/refs/tags/v0.4.0.zip"
    )


def test_a_repository_without_releases_has_no_newer_version(monkeypatch):
    answer(monkeypatch, refused(404))

    assert updates.latest() is None


@pytest.mark.parametrize(
    ("said", "told"),
    [
        (refused(403), "in an hour"),
        (refused(500), "error \\(500\\)"),
        (urllib.error.URLError("no route"), "could not be reached"),
        (TimeoutError(), "could not be reached"),
        (b"<html>sign in to this wifi</html>", "could not be reached"),
        (b"[]", "could not be reached"),
        ({"tag_name": "nightly"}, "no version number"),
        ({"tag_name": "v1.2.3/../../../x"}, "no version number"),
        ({"tag_name": "v1.2.3\n"}, "no version number"),
        ({"tag_name": 4}, "no version number"),
        ({}, "no version number"),
    ],
)
def test_anything_else_is_a_reason_in_plain_words(monkeypatch, said, told):
    answer(monkeypatch, said)

    with pytest.raises(UpdateError, match=told):
        updates.latest()


def test_an_answer_that_leads_away_from_github_is_not_followed():
    request = updates.urllib.request.Request(updates.LATEST_RELEASE, headers=updates.HEADERS)
    handler = updates._StayOnGitHub()

    moved = handler.redirect_request(
        request, None, 301, "", {}, "https://api.github.com/repositories/1/releases/latest"
    )
    with pytest.raises(urllib.error.HTTPError):
        handler.redirect_request(request, None, 302, "", {}, "https://api.github.com.example.org/")

    assert moved.full_url.endswith("/repositories/1/releases/latest")
    assert set(updates.HEADERS.values()) == {"freefall-windows", "application/vnd.github+json"}


# ------------------------------------------------------------------ how it was installed
RECEIPT = """[tool]
requirements = [{ name = "freefall-win", url = "https://github.com/x" }]
entrypoints = [{ name = "freefall-win", install-path = "C:/Users/me/.local/bin/freefall-win.exe", from = "freefall-win" }]
"""
OURS = "https://github.com/JASGENIUS/freefall-windows/archive/refs/heads/main.zip"


def installed_from(monkeypatch, tmp_path, origin, *, receipt=RECEIPT, name="freefall-win"):
    environment = tmp_path / name
    environment.mkdir()
    if receipt:
        (environment / "uv-receipt.toml").write_text(receipt)
    monkeypatch.setattr(updates.sys, "prefix", str(environment))
    package = SimpleNamespace(read_text=lambda _name: None if origin is None else json.dumps(origin))
    monkeypatch.setattr(updates.metadata, "distribution", lambda _name: package)
    return environment


def test_a_copy_uv_installed_from_the_repository_is_recognized(monkeypatch, tmp_path):
    environment = installed_from(monkeypatch, tmp_path, {"url": OURS.lower(), "archive_info": {}})

    install = updates.find_install()

    assert (install.kind, install.folder) == (INSTALLED, environment)
    assert [os.path.basename(command) for command in install.commands] == ["freefall-win.exe"]


def test_a_copy_that_runs_from_its_source_folder_is_never_installed_over(monkeypatch, tmp_path):
    installed_from(monkeypatch, tmp_path, {"url": "file:///E:/code", "dir_info": {"editable": True}})

    install = updates.find_install()

    assert install.kind == SOURCE and updates.make_job("0.4.0", install).folder == ""
    assert updates.make_job("0.4.0", install).install == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"origin": {"url": "https://github.com/somebody/freefall-windows/archive/main.zip"}},
        {"origin": {"url": "https://github.com/JASGENIUS/freefall-windows-fork/archive/main.zip"}},
        {"origin": None},
        {"origin": {"url": OURS}, "receipt": ""},
        {"origin": {"url": OURS}, "receipt": "not = [toml"},
        {"origin": {"url": OURS}, "name": "venv"},
    ],
)
def test_any_other_copy_is_left_to_the_user(monkeypatch, tmp_path, changes):
    installed_from(monkeypatch, tmp_path, **changes)

    assert updates.find_install().kind == OTHER


# ------------------------------------------------------------------ uv
@pytest.fixture
def uv(monkeypatch, tmp_path):
    monkeypatch.setattr(updates.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(updates.shutil, "which", lambda _name: None)
    monkeypatch.setattr(updates.trust, "safe_owner", lambda _path, **_options: True)
    program = tmp_path / ".local" / "bin" / ("uv" if IS_MAC else "uv.exe")
    program.parent.mkdir(parents=True)
    program.write_bytes(b"")
    return program


def test_uv_is_found_where_it_installs_itself_even_when_path_does_not_know_yet(uv):
    assert FIND_UV() == str(uv)


def test_a_uv_that_somebody_else_can_replace_is_not_run(uv, monkeypatch):
    monkeypatch.setattr(updates.trust, "safe_owner", lambda path, **_options: path != uv.parent)

    with pytest.raises(UpdateError, match="another account"):
        FIND_UV()


@pytest.mark.parametrize("freefall_too", [True, False])
def test_a_sandbox_that_can_change_uv_only_counts_where_it_cannot_change_freefall(uv, monkeypatch, freefall_too):
    def safe_owner(path, *, allow_capabilities=False):
        in_the_sandbox = path in (uv, uv.parent) or (freefall_too and path == updates.Path(sys.prefix))
        return allow_capabilities or not in_the_sandbox

    monkeypatch.setattr(updates.trust, "safe_owner", safe_owner)

    if freefall_too:
        assert FIND_UV() == str(uv)
    else:
        with pytest.raises(UpdateError, match="another account"):
            FIND_UV()


def test_a_missing_uv_is_said(uv, monkeypatch):
    uv.unlink()
    monkeypatch.setattr(updates.shutil, "which", lambda _name: "uv.exe")  # found in the current folder: not used

    with pytest.raises(UpdateError, match="not found"):
        FIND_UV()


# ------------------------------------------------------------------ fetching and trying out
@pytest.fixture
def runs(monkeypatch):
    """What would have been run, as (command, environment)."""
    made = []
    said = {"text": ""}

    def run(command, env, _limit, _stop):
        made.append((command, env))
        if isinstance(said["text"], Exception) and "selftest" in command[-1]:
            raise said["text"]
        return said["text"] or "freefall-win 0.4.0 works\n"

    monkeypatch.setattr(updates, "_run", run)
    monkeypatch.setattr(updates, "find_uv", lambda: "C:/uv.exe")
    monkeypatch.setenv("MADE_UP_API_KEY", "secret")
    return SimpleNamespace(made=made, said=said)


def test_a_release_is_installed_beside_the_running_one_and_tried_out_there(runs):
    updates.fetch("0.4.0", GOES_ON)
    (install, env), (test, test_env) = runs.made
    stage = updates.Path(env["UV_TOOL_DIR"])

    assert install[:3] == ("C:/uv.exe", "tool", "install") and install[-1] == updates.source_of("0.4.0")
    assert "--force" not in install and stage.parent == updates.folder() and stage.is_dir()
    python = "bin/python" if IS_MAC else "Scripts/python.exe"
    assert test[0] == str(stage / "freefall-win" / python) and test[-1] == "freefall_win.selftest"
    assert "MADE_UP_API_KEY" not in env and "MADE_UP_API_KEY" not in test_env
    assert updates.is_fetched("0.4.0") and not updates.is_fetched("0.4.1")


def test_what_is_already_there_is_not_fetched_again(runs):
    updates.fetch("0.4.0", GOES_ON)
    updates.fetch("0.4.0", GOES_ON)

    assert len(runs.made) == 2


@pytest.mark.parametrize("said", [UpdateError("code 1"), "freefall-win 0.3.9 works"])
def test_a_release_that_does_not_pass_its_own_test_is_not_used(runs, said):
    runs.said["text"] = said

    with pytest.raises(UpdateError, match="stays as it is"):
        updates.fetch("0.4.0", GOES_ON)

    assert not updates.is_fetched("0.4.0")


def test_a_command_runs_with_its_words_in_the_log(tmp_path):
    good = updates._run((sys.executable, "-c", "print('hello')"), dict(os.environ), 60, GOES_ON)
    with pytest.raises(UpdateError, match="code 3"):
        updates._run((sys.executable, "-c", "import sys; print('no'); sys.exit(3)"), dict(os.environ), 60, GOES_ON)

    assert good.strip() == "hello" and updates.log_path().read_text().split() == ["hello", "no"]


def test_a_command_ends_when_freefall_closes_or_it_takes_too_long():
    closing = threading.Event()
    closing.set()
    waits = (sys.executable, "-c", "import time; time.sleep(60)")

    for limit, stop in ((60, closing), (0, GOES_ON)):
        with pytest.raises(UpdateError):
            updates._run(waits, dict(os.environ), limit, stop)


# ------------------------------------------------------------------ handing over
def test_the_job_installs_offline_into_the_same_place_and_holds_no_secret(runs, tmp_path):
    install = Install(INSTALLED, tmp_path / "tools" / "freefall-win", (str(tmp_path / "bin" / "freefall-win.exe"),))

    job = updates.make_job("0.4.0", install)
    job.write(tmp_path / "job.json")

    assert {"--offline", "--force"} <= set(job.install) and job.install[-1] == updates.source_of("0.4.0")
    assert job.set_env == {"UV_TOOL_DIR": str(tmp_path / "tools"), "UV_TOOL_BIN_DIR": str(tmp_path / "bin")}
    assert updates.Path(job.before).parent == tmp_path / "tools" and job.before != job.folder
    assert "MADE_UP_API_KEY" in job.drop_env and "secret" not in (tmp_path / "job.json").read_text()


def test_the_helper_does_nothing_when_freefall_closes_without_a_go(monkeypatch, tmp_path):
    harmless = tmp_path / "freefall-win.exe"
    harmless.write_bytes(b"")
    monkeypatch.setattr(updates, "program", lambda: harmless)

    before = updates.is_changing_over()
    helper = updates.hand_over("0.4.0", Install(SOURCE, tmp_path))
    waiting, during = helper.poll() is None, updates.is_changing_over()
    helper.stdin.close()  # as it is when this Freefall is quit, or crashes
    code = helper.wait(30)

    assert (before, waiting, during, updates.is_changing_over()) == (False, True, True, False) and code == 0
    assert not (updates.folder() / update_helper.STATE).exists()


def test_a_helper_that_is_gone_cannot_be_told_to_go():
    helper = subprocess.Popen([sys.executable, "-c", "pass"], stdin=subprocess.PIPE)
    helper.wait(30)
    helper.stdin.close()

    with pytest.raises((UpdateError, ValueError)):
        updates.go(helper)


def test_a_helper_that_does_not_start_leaves_freefall_running(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, "program", lambda: tmp_path / "gone.exe")
    with pytest.raises(UpdateError, match="Quit Freefall"):
        updates.hand_over("0.4.0", Install(SOURCE, tmp_path))
    (tmp_path / "freefall-win.exe").write_bytes(b"")
    monkeypatch.setattr(updates, "program", lambda: tmp_path / "freefall-win.exe")

    monkeypatch.setattr(updates, "base_python", lambda: tmp_path / "no-python.exe")
    with pytest.raises(UpdateError, match="could not start"):
        updates.hand_over("0.4.0", Install(SOURCE, tmp_path))
    fails = tmp_path / "helper.py"
    fails.write_text("raise SystemExit('nothing works')")
    monkeypatch.setattr(updates, "base_python", lambda: updates.Path(sys.executable))
    monkeypatch.setattr(updates.update_helper, "__file__", str(fails))
    with pytest.raises(UpdateError, match="could not start"):
        updates.hand_over("0.4.0", Install(SOURCE, tmp_path))


def test_the_helper_needs_nothing_but_python():
    code = "import runpy,sys; runpy.run_path(sys.argv[1], run_name='x'); print('PySide6' in sys.modules)"
    done = subprocess.run(
        [str(updates.base_python()), "-I", "-S", "-c", code, update_helper.__file__],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert (done.stdout.strip(), done.stderr) == ("False", "")


# ------------------------------------------------------------------ after a start
def test_a_running_freefall_says_so_and_tells_of_the_update_once():
    updates.say_running()
    running = update_helper.read_json(updates.folder() / update_helper.RUNNING)
    nothing = updates.last_result()
    state = updates.folder() / update_helper.STATE
    update_helper.write_json(state, {"version": "0.4.0", "result": "failed", "failures": 2, "told": False})

    assert running == {"version": freefall_win.__version__, "pid": os.getpid()} and nothing is None
    assert updates.last_result() == ("failed", "0.4.0") and updates.last_result() is None
    assert updates.gave_up_on("0.4.0") and not updates.gave_up_on("0.4.1")
