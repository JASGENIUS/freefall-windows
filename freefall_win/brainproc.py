"""Start and stop the Freefall brain this app owns.

The brain is `freefall serve` on a loopback port. It is started with a fresh
owner token, so it serves only this app, and without the user's API keys, so
the only model that can receive the screen is the one named here. When that
model needs a key, the brain gets that one key and no other.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import protocol

HOST = "127.0.0.1"
START_TIMEOUT_S = 30.0
STOP_TIMEOUT_S = 5.0
POLL_S = 0.15
OWNER_TOKEN_ENV = "FREEFALL_OWNER_TOKEN"

# Never passed to a program this app starts: a key in the environment must not
# pick a hosted model, safety checker or speech service the user did not choose
# here, and the programs have no use for the user's other credentials.
SECRET_SUFFIXES = ("_KEY", "_KEY_ID", "_TOKEN", "_SECRET", "PASSWORD", "_PASS", "_PAT", "_CREDENTIALS")
SECRET_NAMES = frozenset({"DATABASE_URL", "MYSQL_PWD"})
CREATE_NO_WINDOW = 0x0800_0000


class BrainError(RuntimeError):
    """The brain could not be started."""


@dataclass(frozen=True)
class BrainSpec:
    """What the brain plans, checks and transcribes with."""

    provider: str
    decider: str = "local"
    stt: str | None = None
    key_env: str = ""  # the variable the brain reads its one API key from
    key: str = field(default="", repr=False)


@dataclass(frozen=True)
class BrainHandle:
    """A running brain: where it listens and the token that proves ownership."""

    process: subprocess.Popen
    port: int
    owner_token: str
    log_path: Path

    @property
    def url(self) -> str:
        return f"ws://{HOST}:{self.port}/v1/session"


def python_executable() -> str:
    """The console Python next to this one. The app itself runs under pythonw,
    which has no standard streams of its own; child processes get python.exe."""
    current = Path(sys.executable)
    if current.name.lower() == "pythonw.exe":
        console = current.with_name("python.exe")
        if console.exists():
            return str(console)
    return str(current)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


def without_secrets(environ: dict[str, str]) -> dict[str, str]:
    """`environ` without the variables that look like keys, tokens or passwords."""
    return {
        name: value
        for name, value in environ.items()
        if not name.upper().endswith(SECRET_SUFFIXES) and name.upper() not in SECRET_NAMES
    }


def child_environment(
    environ: dict[str, str], owner_token: str, port: int, spec: BrainSpec | None = None
) -> dict[str, str]:
    """The brain's environment: the user's, minus API keys, plus the owner token and the key of the chosen planner."""
    env = without_secrets(environ)
    if spec is not None and spec.key:
        env[spec.key_env] = spec.key
    env[OWNER_TOKEN_ENV] = owner_token
    env["FREEFALL_PORT"] = str(port)
    return env


def serve_command(python: str, port: int, spec: BrainSpec) -> list[str]:
    argv = [
        python,
        "-I",
        "-B",
        "-X",
        "utf8",
        "-m",
        "freefall_win.brain",
        "serve",
        "--host",
        HOST,
        "--port",
        str(port),
        "--provider",
        spec.provider,
        "--decider",
        spec.decider,
        "--only-named-hosted",
    ]
    if spec.stt:
        argv += ["--stt", spec.stt]
    return argv


def _listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((HOST, port)) == 0


def _log_tail(path: Path, lines: int = 6) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.strip().splitlines()[-lines:])


def start(spec: BrainSpec, log_dir: Path, python: str | None = None) -> BrainHandle:
    """Start a brain and wait until it listens. Raises BrainError otherwise."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "brain.log"
    port = free_port()
    token = protocol.new_owner_token()
    flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                serve_command(python or python_executable(), port, spec),
                env=child_environment(dict(os.environ), token, port, spec),
                cwd=str(log_dir),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=flags,
            )
    except OSError as exc:
        raise BrainError(f"The Freefall brain could not start: {exc.strerror or exc}") from exc
    deadline = time.monotonic() + START_TIMEOUT_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise BrainError(f"The Freefall brain stopped while starting.\n{_log_tail(log_path)}")
        if _listening(port):
            return BrainHandle(process, port, token, log_path)
        time.sleep(POLL_S)
    stop_process(process)
    raise BrainError(f"The Freefall brain did not answer within {START_TIMEOUT_S:.0f} seconds.\n{_log_tail(log_path)}")


def _taskkill() -> str:
    """Windows' own taskkill, by full path so nothing on PATH can stand in for it."""
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe")


def stop_process(process: subprocess.Popen) -> None:
    """End a process and everything it started.

    The process we hold is often only a launcher: `claude` is a .cmd shim run
    by cmd.exe, and a virtual environment's python.exe starts the real one.
    Ending the launcher alone would leave the real program running.
    """
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [_taskkill(), "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=STOP_TIMEOUT_S,
                creationflags=CREATE_NO_WINDOW,
                check=False,
            )
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=STOP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        process.kill()


def control_file(port: int) -> Path:
    """Where the brain on `port` writes the address and token of its control channel."""
    return Path.home() / ".freefall" / f"control-{port}.json"


def stop(handle: BrainHandle) -> None:
    stop_process(handle.process)
    # A brain ended this way cannot tidy up: do not leave its control token behind.
    with contextlib.suppress(OSError):
        control_file(handle.port).unlink(missing_ok=True)
