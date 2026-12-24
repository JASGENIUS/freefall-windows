"""The helper that changes an installed Freefall over, on folders made for the test. Nothing real is installed,
started or written to the registry."""

import json
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from systems import on_windows

from freefall_win import update_helper
from freefall_win.update_helper import App, Helper, Job

# Stand-ins for uv: they fill the folder given as the first argument, one of them only halfway.
INSTALLS = (
    "import pathlib,sys; env=pathlib.Path(sys.argv[1]); (env/'Scripts').mkdir(parents=True); "
    "(env/'is').write_text('new'); (env/'Scripts'/'freefall-win.exe').write_text('new'); "
    "pathlib.Path(sys.argv[2]).write_text('new')"
)
BREAKS_OFF = (
    "import pathlib,sys; env=pathlib.Path(sys.argv[1]); env.mkdir(); (env/'is').write_text('half'); "
    "pathlib.Path(sys.argv[2]).unlink(); print('no space left'); sys.exit(2)"
)


class FakeProcess:
    pid, returncode = 4242, None

    def poll(self):
        return self.returncode


class Place:
    """An installed Freefall and a helper for it."""

    def __init__(self, tmp_path, monkeypatch):
        self.here, self.env = tmp_path / "updates", tmp_path / "tools" / "freefall-win"
        self.command, self.log = tmp_path / "bin" / "freefall-win.exe", tmp_path / "update.log"
        self.program = self.env / "Scripts" / "freefall-win.exe"
        for folder in (self.here, self.program.parent, self.command.parent):
            folder.mkdir(parents=True)
        for file in (self.env / "is", self.program, self.command):
            file.write_text("old")
        self.starts, self.options, self.ended, self.registry = [], [], [], {}
        self.version, self.comes_up = "0.4.0", True
        monkeypatch.setattr(Helper, "_installed_version", lambda _self: self.version)
        monkeypatch.setattr(Helper, "_start", lambda _self, *options: self._start(*options))
        monkeypatch.setattr(update_helper, "stop_tree", self.ended.append)
        monkeypatch.setitem(sys.modules, "winreg", self._winreg())

    def _winreg(self):
        def delete(_key, name):
            if self.registry.pop(name, None) is None:
                raise FileNotFoundError(name)

        class Key:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return None

        return SimpleNamespace(
            HKEY_CURRENT_USER=0,
            KEY_SET_VALUE=0,
            REG_SZ=1,
            CreateKey=lambda *_a: Key(),
            OpenKey=lambda *_a: Key(),
            SetValueEx=lambda _key, name, _zero, _kind, value: self.registry.update({name: value}),
            DeleteValue=delete,
        )

    def _start(self, *options) -> FakeProcess:
        self.options.append(options)
        found = (self.env / "is").read_text()
        self.starts.append(found)
        process = FakeProcess()
        if found == "new" and self.comes_up:
            update_helper.write_json(self.here / update_helper.RUNNING, {"version": self.version})
        elif found == "new":
            process.returncode = 1
        return process

    def helper(self, script=INSTALLS, **changes) -> Helper:
        job = Job(
            1,
            "0.4.0",
            str(self.program),
            str(self.log),
            folder=str(self.env),
            before=str(self.env.with_name(".freefall-win-1a2b")),
            commands=(str(self.command),),
            install=(sys.executable, "-c", script, str(self.env), str(self.command)),
        )
        return Helper(self.here, Job(**{**job.__dict__, **changes}))

    @property
    def state(self) -> dict:
        return update_helper.read_json(self.here / update_helper.STATE)

    def is_the_old_one(self) -> bool:
        return [f.read_text() for f in (self.env / "is", self.program, self.command)] == ["old"] * 3


@pytest.fixture
def place(tmp_path, monkeypatch):
    return Place(tmp_path, monkeypatch)


def test_the_new_one_takes_the_place_of_the_old_one(place):
    stage = place.here / "stage-x"
    stage.mkdir()
    (place.here / update_helper.FETCHED).write_text("{}")

    assert place.helper().run()

    assert place.starts == ["new"] and place.command.read_text() == "new"
    assert place.options == [(update_helper.BY_HELPER,)]
    assert place.state == {"version": "0.4.0", "result": "updated", "failures": 0, "told": False}
    assert [f.name for f in place.env.parent.iterdir()] == ["freefall-win"]  # nothing left beside it for uv to find
    assert not stage.exists() and not (place.here / update_helper.FETCHED).exists() and place.registry == {}


def test_an_install_that_breaks_off_brings_the_old_one_back(place):
    assert not place.helper(BREAKS_OFF).run()

    assert place.is_the_old_one() and place.starts == ["old"]
    assert place.state["result"] == "failed" and place.registry == {}
    assert "no space left" in place.log.read_text()


def test_a_new_one_that_closes_while_starting_is_taken_back(place):
    place.comes_up = False

    assert not place.helper().run()

    assert place.starts == ["new", "old"] and place.is_the_old_one() and place.state["result"] == "failed"


def test_a_new_one_that_never_says_it_runs_is_ended_and_taken_back(place, monkeypatch):
    monkeypatch.setattr(update_helper, "START_LIMIT_S", 0.0)

    assert not place.helper().run()

    assert place.ended == [4242] and place.starts == ["new", "old"] and place.is_the_old_one()


def test_another_version_than_the_one_wanted_is_taken_back(place):
    place.version = "0.1.0"

    assert not place.helper().run()

    assert place.starts == ["old"] and place.is_the_old_one()


def test_a_missing_uv_leaves_the_old_one_in_place(place):
    assert not place.helper(install=(str(place.here / "no-uv.exe"),)).run()

    assert place.starts == ["old"] and place.is_the_old_one()


def test_an_old_one_that_cannot_be_moved_is_left_alone(place, monkeypatch):
    monkeypatch.setattr(update_helper, "MOVE_LIMIT_S", 0.0)
    before = place.env.with_name(".freefall-win-1a2b")
    before.write_text("in the way")

    assert not place.helper().run()

    assert place.starts == ["old"] and place.is_the_old_one()


def test_failures_of_the_same_version_are_counted(place):
    place.helper(BREAKS_OFF).run()
    place.helper(BREAKS_OFF).run()
    twice = place.state["failures"]
    place.helper(BREAKS_OFF, version="0.4.1").run()

    assert twice == 2 and place.state["failures"] == 1


def test_a_full_disk_does_not_keep_the_old_one_from_coming_back(place, monkeypatch):
    def full(*_args):
        raise OSError(28, "no space left on device")

    monkeypatch.setattr(update_helper, "write_json", full)

    assert not place.helper(BREAKS_OFF).run()

    assert place.starts == ["old"] and place.is_the_old_one() and place.registry == {}


def test_what_did_not_work_is_moved_away_before_it_is_deleted(place, monkeypatch):
    helper = place.helper(BREAKS_OFF)
    monkeypatch.setattr(update_helper, "remove", lambda _folder: False)  # all of it is in use
    (place.here / update_helper.KEPT).mkdir()
    helper._keep_commands = lambda: update_helper.shutil.copy2(place.command, place.here / update_helper.KEPT)

    helper.run()

    assert place.is_the_old_one() and (place.here / "old-freefall-win-1a2b-broken" / "is").read_text() == "half"


@on_windows
def test_a_recovery_that_does_not_work_is_tried_at_the_next_sign_in_too(place, monkeypatch):
    helper = place.helper()
    update_helper.move(place.env, helper.before)
    with monkeypatch.context() as patch:
        patch.setattr(update_helper, "move", lambda *_a: (_ for _ in ()).throw(PermissionError("in use")))
        helper.recover()
    again = dict(place.registry)
    helper.recover()

    assert update_helper.RUN_ONCE_NAME in again and place.is_the_old_one() and place.registry == {}


def test_while_one_helper_works_nobody_else_can(place):
    first, second = place.helper(), place.helper()

    assert first.hold() and not second.hold()
    first._let_go()
    assert second.hold()
    second._let_go()


@on_windows
def test_after_a_power_cut_the_next_sign_in_brings_the_old_one_back(place):
    helper = place.helper()
    helper._keep_commands()
    helper._recover_at_logon()
    command = place.registry[update_helper.RUN_ONCE_NAME]
    update_helper.move(place.env, helper.before)
    place.env.mkdir()  # as far as uv got
    (place.env / "is").write_text("half")
    place.command.unlink()

    helper.recover()

    assert place.is_the_old_one() and place.starts == [] and place.state["result"] == "failed"
    assert command.endswith('update_helper.py" recover') and len(command) <= update_helper.RUN_ONCE_CHARS


def test_a_power_cut_after_the_new_one_ran_only_clears_up(place):
    helper = place.helper()
    update_helper.move(place.env, helper.before)
    helper._install()
    update_helper.write_json(place.here / update_helper.RUNNING, {"version": "0.4.0"})

    helper.recover()

    assert (place.env / "is").read_text() == "new" and not helper.before.exists()


def test_a_file_in_use_is_moved_out_of_uvs_folder_and_cleared_away_next_time(place, monkeypatch):
    kept = []

    def remove(folder: Path) -> bool:
        kept.append(folder)
        return False

    helper = place.helper()
    update_helper.move(place.env, helper.before)
    with monkeypatch.context() as patch:
        patch.setattr(update_helper, "remove", remove)
        helper._drop(helper.before)

    assert kept == [place.here / "old-freefall-win-1a2b"] and kept[0].is_dir() and not helper.before.exists()
    helper._clear_leftovers()
    assert not kept[0].exists()


def test_with_nothing_to_install_freefall_is_only_started_again(place):
    assert place.helper(folder="", before="").run()

    assert place.starts == ["old"] and place.is_the_old_one() and place.state["result"] == "updated"


def test_the_install_does_not_get_the_variables_it_is_not_meant_to_see(place, monkeypatch):
    monkeypatch.setenv("MADE_UP_API_KEY", "secret")
    script = "import os; print(os.environ.get('MADE_UP_API_KEY'), os.environ['UV_TOOL_DIR'])"

    helper = place.helper(script, drop_env=("made_up_api_key",), set_env={"UV_TOOL_DIR": "tools here"})
    helper._install()

    assert place.log.read_text().strip() == "None tools here"


def test_a_job_survives_being_written_down(place, tmp_path):
    job = place.helper(set_env={"A": "b"}, drop_env=("C",)).job
    job.write(tmp_path / "job.json")

    assert Job.read(tmp_path / "job.json") == job
    with pytest.raises(TypeError):
        (tmp_path / "job.json").write_text(json.dumps({**job.__dict__, "more": 1}))
        Job.read(tmp_path / "job.json")


@on_windows
def test_it_waits_for_freefall_to_close_and_ends_one_that_hangs(monkeypatch):
    closes = subprocess.Popen([sys.executable, "-c", "pass"])
    App(closes.pid).wait()
    code = closes.wait(10)
    hangs = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(update_helper, "END_LIMIT_S", 0.2)
    App(hangs.pid).wait()

    assert code == 0 and hangs.wait(10) == 1


@on_windows
def test_a_freefall_that_is_not_there_cannot_be_watched():
    with pytest.raises(OSError, match="cannot be watched"):
        App(0)


def test_a_command_that_takes_too_long_is_ended(tmp_path):
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        update_helper.run_to_the_end(
            (sys.executable, "-c", "import time; time.sleep(60)"), {}, tmp_path, str(tmp_path / "log"), 0.2
        )

    assert time.monotonic() - started < 30


def test_a_long_log_is_put_aside(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "update.log"
    path.parent.mkdir()
    path.write_text("x" * 100)
    monkeypatch.setattr(update_helper, "LOG_BYTES", 50)
    monkeypatch.setattr(update_helper.log, "handlers", [])

    update_helper.configure_logging(path)
    update_helper.log.info("hello")
    [handler] = update_helper.log.handlers
    handler.close()

    assert "hello" in path.read_text() and path.with_suffix(".log.1").read_text() == "x" * 100


def test_the_old_one_is_never_left_where_a_later_start_would_put_it_back(tmp_path):
    """On another drive it cannot be moved to the helper's own folder. A Mac's launcher puts back what is named like
    a Freefall that waits, so then it gets another name."""
    here, old = tmp_path / "updates", tmp_path / "tools" / ".freefall-win-1a2b3c4d"
    old.mkdir(parents=True)  # `here` is not there, so moving it there fails as it does between drives

    gone = Helper(here, Job(1, "0.4.0", "", ""))._set_aside(old)

    assert gone.name.endswith(update_helper.BROKEN) and gone.is_dir() and not old.exists()
