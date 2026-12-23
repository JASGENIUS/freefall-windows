"""Puts a newer Freefall in the place of the old one while Freefall is closed, then starts it.

updates.py copies this file to Freefall's updates folder and runs it there, on the Python that Freefall's own
environment was made from. So nothing of the install is in use while it is replaced. That is also why this file may
import nothing but the standard library.

uv empties an environment before it fills it again, and a reinstall that breaks off leaves a Freefall that does not
start. So the old environment is moved aside first, and moved back unless the new Freefall says that it runs.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import msvcrt
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import BinaryIO

JOB = "job.json"  # what to do, written by the app
STATE = "state.json"  # how the last update went, for the app to tell the user
RUNNING = "running.json"  # the app writes this once it is up
FETCHED = "fetched.json"  # which version waits in which STAGE folder, already tried out
STAGE, OLD, KEPT = "stage-", "old-", "commands"  # folders beside this file
UPDATED, FAILED = "updated", "failed"
READY = "ready"  # printed once the app is being watched, so it can close
GO = "go"  # the answer from an app that is about to close. Without it, nothing is changed
CHANGING = "changing.lock"  # held while Freefall is being changed over, so that nobody opens it meanwhile
RECOVER = "recover"
BY_HELPER = "--by-update-helper"  # how the app knows that it may start while the lock is held

END_LIMIT_S = 60.0  # for the app to close by itself
INSTALL_LIMIT_S = 600.0
CHECK_LIMIT_S = 60.0
START_LIMIT_S = 120.0  # for the new Freefall to say that it runs. The first start after an install is slow
MOVE_LIMIT_S = 20.0  # a virus scanner can hold on to a new file for a moment
POLL_S = 0.25
LOG_BYTES = 512_000

CREATE_NO_WINDOW = 0x0800_0000
SYNCHRONIZE, PROCESS_TERMINATE, WAIT_OBJECT_0 = 0x0010_0000, 0x0001, 0
RUN_ONCE = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
RUN_ONCE_NAME = "FreefallUpdate"
RUN_ONCE_CHARS = 260  # Windows ignores a longer command

log = logging.getLogger("freefall_update")


@dataclass(frozen=True)
class Job:
    """What the app asks for. Without `folder` there is nothing to install, only Freefall to start again."""

    pid: int  # the app that is about to close
    version: str  # the one to go to
    program: str  # freefall-win.exe
    log: str
    folder: str = ""  # uv's environment for Freefall
    before: str = ""  # where the old one waits meanwhile. On the same drive, so moving it is one step
    commands: tuple[str, ...] = ()  # the copies of the programs that uv keeps on PATH
    install: tuple[str, ...] = ()  # the command that installs the new one
    set_env: dict[str, str] = field(default_factory=dict)
    drop_env: tuple[str, ...] = ()  # names of variables the install does not get to see

    @classmethod
    def read(cls, path: Path) -> Job:
        raw = json.loads(path.read_text(encoding="utf-8"))
        lists = {name: tuple(raw[name]) for name in ("commands", "install", "drop_env")}
        return cls(**{**raw, **lists})

    def write(self, path: Path) -> None:
        write_json(path, asdict(self))


def write_json(path: Path, data: dict) -> None:
    """In one step, so that nobody reads half a file."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def remove(folder: Path) -> bool:
    """Delete a folder. A program file that is in use anywhere stays. True when nothing is left."""

    def writable(function: Callable, path: str, _error: BaseException) -> None:
        with contextlib.suppress(OSError):
            os.chmod(path, stat.S_IWRITE)
            function(path)

    if folder.exists():
        shutil.rmtree(folder, onexc=writable)
    return not folder.exists()


def move(source: Path, target: Path) -> None:
    deadline = time.monotonic() + MOVE_LIMIT_S
    while True:
        try:
            source.rename(target)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(POLL_S)


def hold(path: Path) -> BinaryIO | None:
    """Take a lock file, or None when another program has it. Windows lets go of it when this program ends."""
    held = path.open("a+b")
    held.seek(0)
    try:
        msvcrt.locking(held.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        held.close()
        return None
    return held


def stop_tree(pid: int) -> None:
    taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            [str(taskkill), "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=10,
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )


class App:
    """The Freefall that is about to close. Held by handle, so another program that gets its number is safe."""

    def __init__(self, pid: int) -> None:
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.OpenProcess.restype = ctypes.c_void_p
        self._handle = ctypes.c_void_p(self._kernel32.OpenProcess(SYNCHRONIZE | PROCESS_TERMINATE, False, pid))
        if not self._handle:
            raise OSError(ctypes.get_last_error(), f"process {pid} cannot be watched")

    def _ended(self, seconds: float) -> bool:
        return self._kernel32.WaitForSingleObject(self._handle, int(seconds * 1000)) == WAIT_OBJECT_0

    def wait(self) -> None:
        """Until it is gone. One that hangs while closing has no windows left, and is ended."""
        if not self._ended(END_LIMIT_S):
            log.info("the old Freefall did not close by itself and is ended")
            self._kernel32.TerminateProcess(self._handle, 1)
            self._ended(END_LIMIT_S)
        self._kernel32.CloseHandle(self._handle)


class Helper:
    def __init__(self, here: Path, job: Job) -> None:
        self.here, self.job = here, job
        self.folder, self.before = Path(job.folder), Path(job.before)
        self.held: BinaryIO | None = None

    def hold(self) -> bool:
        """Keep everybody else from opening Freefall. False when another helper is at work."""
        self.held = hold(self.here / CHANGING)
        return self.held is not None

    def _let_go(self) -> None:
        if self.held is not None:
            self.held.close()
            self.held = None

    def run(self) -> bool:
        """Called once the app is gone. Whatever happens, a Freefall is started at the end."""
        if not self.job.folder:
            self._note(UPDATED)
            self._let_go()
            self._start()
            return True
        try:
            if self._replace():
                return True
        except Exception:
            log.exception("the update did not work")
        if self.put_back():  # before anything else that could go wrong
            self._forget_recovery()
        self._note(FAILED)
        self._let_go()
        self._start()
        return False

    def _replace(self) -> bool:
        """Install the new one where the old one was, and start it. False when it does not come up."""
        clearing = threading.Thread(target=self._clear_leftovers)
        clearing.start()  # beside the install, to be gone for as short as possible
        try:
            self._keep_commands()
            self._recover_at_logon()
            move(self.folder, self.before)
            self._install()
        finally:
            clearing.join()
        self._note(UPDATED)
        (self.here / RUNNING).unlink(missing_ok=True)
        process = self._start(BY_HELPER)
        if not self._came_up(process):
            stop_tree(process.pid)
            return False
        log.info("version %s runs", self.job.version)
        self._let_go()
        self._forget_recovery()
        self._drop(self.before)
        return True

    # ------------------------------------------------------------- the new one
    def _install(self) -> None:
        dropped = {name.upper() for name in self.job.drop_env}
        env = {name: value for name, value in os.environ.items() if name.upper() not in dropped}
        run_to_the_end(self.job.install, env | self.job.set_env, self.here, self.job.log, INSTALL_LIMIT_S)
        there = self._installed_version()
        if there != self.job.version:
            raise RuntimeError(f"wanted version {self.job.version}, got {there[:40]!r}")
        if not Path(self.job.program).is_file():
            raise RuntimeError("the program is not there")

    def _installed_version(self) -> str:
        python = str(self.folder / "Scripts" / "python.exe")
        answer = subprocess.run(
            [python, "-I", "-c", "import freefall_win as f; print(f.__version__)"],
            capture_output=True,
            text=True,
            timeout=CHECK_LIMIT_S,
            creationflags=CREATE_NO_WINDOW,
            check=True,
        )
        return answer.stdout.strip()

    def _start(self, *options: str) -> subprocess.Popen:
        log.info("starting Freefall")
        nothing = subprocess.DEVNULL
        return subprocess.Popen(
            [self.job.program, *options], cwd=Path.home(), stdin=nothing, stdout=nothing, stderr=nothing
        )

    def _came_up(self, process: subprocess.Popen) -> bool:
        deadline = time.monotonic() + START_LIMIT_S
        while time.monotonic() < deadline:
            if self._runs():
                return True
            if process.poll() is not None:
                log.info("the new Freefall closed while starting (%s)", process.returncode)
                return False
            time.sleep(POLL_S)
        log.info("the new Freefall did not come up in time")
        return False

    def _runs(self) -> bool:
        return read_json(self.here / RUNNING).get("version") == self.job.version

    # ------------------------------------------------------------- the old one
    def put_back(self) -> bool:
        """The old Freefall, back where it was. True when it is there."""
        if not self.before.is_dir():
            return self.folder.is_dir()  # it was never moved
        broken = self.before.with_name(f"{self.before.name}-broken")
        try:  # moved, not deleted: that works at once, and as a whole or not at all
            if self.folder.exists():
                move(self.folder, broken)
            move(self.before, self.folder)
        except OSError:
            log.exception("the old Freefall could not be moved back; Windows tries again at the next sign-in")
            return False
        for command in self.job.commands:
            kept = self.here / KEPT / Path(command).name
            with contextlib.suppress(OSError):
                if kept.is_file():
                    shutil.copy2(kept, command)
        log.info("the old Freefall is back")
        self._drop(broken)
        return True

    def recover(self) -> None:
        """At sign-in, after the PC went off in the middle of an update."""
        if self._runs():
            self._drop(self.before)
        elif self.before.is_dir():
            if not self.put_back():
                self._recover_at_logon()  # and once more
                return
            self._note(FAILED)
        self._forget_recovery()

    def _keep_commands(self) -> None:
        kept = self.here / KEPT
        remove(kept)
        kept.mkdir()
        for command in self.job.commands:
            if Path(command).is_file():
                shutil.copy2(command, kept)

    def _drop(self, folder: Path) -> None:
        """Delete an environment nobody needs. Out of uv's folder first: files it shares with a Freefall that runs
        cannot be deleted, and uv would warn about what is left. The next update clears that away."""
        gone = self.here / f"{OLD}{folder.name.lstrip('.')}"
        try:
            folder.rename(gone)
        except OSError:  # not there, on another drive, or held on to
            gone = folder
        remove(gone)

    def _clear_leftovers(self) -> None:
        """What was fetched and tried, and what earlier updates could not delete."""
        (self.here / FETCHED).unlink(missing_ok=True)
        for prefix in (STAGE, OLD):
            for folder in self.here.glob(f"{prefix}*"):
                remove(folder)

    # ------------------------------------------------------------- notes
    def _note(self, result: str) -> None:
        """For the app to read. Counts how often the same version failed, so that it is not tried for ever."""
        last = read_json(self.here / STATE)
        failures = last.get("failures", 0) if last.get("version") == self.job.version else 0
        failures = failures + 1 if result == FAILED else failures
        note = {"version": self.job.version, "result": result, "failures": failures, "told": False}
        try:
            write_json(self.here / STATE, note)
        except OSError:  # a full disk, say. Never a reason to leave the user without Freefall
            log.exception("how it went could not be written down")

    def _recover_at_logon(self) -> None:
        """Have Windows run this once at the next sign-in, in case the PC goes off before the update is through."""
        import winreg

        python = Path(sys.executable).with_name("pythonw.exe")
        script = self.here / Path(__file__).name
        command = f'"{python if python.is_file() else sys.executable}" -I -B "{script}" {RECOVER}'
        if len(command) > RUN_ONCE_CHARS:
            log.info("the command to recover at sign-in is too long for Windows, so there is none")
            return
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_ONCE) as key:
            winreg.SetValueEx(key, RUN_ONCE_NAME, 0, winreg.REG_SZ, command)

    def _forget_recovery(self) -> None:
        import winreg

        with (
            contextlib.suppress(OSError),
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_ONCE, 0, winreg.KEY_SET_VALUE) as key,
        ):
            winreg.DeleteValue(key, RUN_ONCE_NAME)


def run_to_the_end(command: tuple[str, ...], env: dict[str, str], cwd: Path, log_path: str, limit_s: float) -> None:
    """Run a command to its end, with what it says in the log. Raises when it fails or takes too long."""
    with open(log_path, "a", encoding="utf-8") as out:
        process = subprocess.Popen(
            list(command),
            env=env,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
        try:
            code = process.wait(limit_s)
        except subprocess.TimeoutExpired:
            stop_tree(process.pid)
            raise
    if code:
        raise RuntimeError(f"{Path(command[0]).name} ended with code {code}")


def configure_logging(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        if path.stat().st_size > LOG_BYTES:
            os.replace(path, path.with_suffix(".log.1"))
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def main(argv: list[str]) -> int:
    here = Path(__file__).resolve().parent
    job = Job.read(here / JOB)
    configure_logging(Path(job.log))
    helper = Helper(here, job)
    if not helper.hold():
        return 1
    if argv == [RECOVER]:
        helper.recover()
        return 0
    app = App(job.pid)
    print(READY, flush=True)  # nothing is printed after this: the app that reads it is about to close
    if sys.stdin.readline().strip() != GO:  # the app thought better of it, was quit by the user, or is gone
        return 0
    app.wait()
    return 0 if helper.run() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
