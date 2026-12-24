"""Finding a newer Freefall, trying it out, and handing over to the helper that puts it in place. No Qt.

A release on GitHub is made only after the tests passed there (.github/workflows/test.yml). A copy that uv installed
gets it like this: `fetch` installs the release in a folder of its own and runs it there once, while the old one goes
on working. `hand_over` starts update_helper.py, and the app closes. A copy that runs from a source folder is never
installed over: it starts again once that folder holds the released version.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from . import __version__, brainproc, mac_app, selftest, settings, update_helper
from .system import trust
from .update_helper import Job, read_json, remove, write_json
from .words import COMPUTER, IS_MAC

log = logging.getLogger("freefall_win")

PACKAGE = "freefall-win"
# The one place updates come from. What GitHub answers is only read for a version number, never for an address.
REPOSITORY = "JASGENIUS/freefall-windows"
HOME_PAGE = f"https://github.com/{REPOSITORY}"
OUR_ADDRESS = re.compile(rf"{re.escape(HOME_PAGE)}(\.git)?(/|$)", re.IGNORECASE)
API = "https://api.github.com/"
LATEST_RELEASE = f"{API}repos/{REPOSITORY}/releases/latest"
HEADERS = {"User-Agent": "freefall-windows", "Accept": "application/vnd.github+json"}  # nothing about the user
VERSION = re.compile(r"(\d{1,4})\.(\d{1,4})\.(\d{1,4})", re.ASCII)
VERSION_LINE = re.compile(r'^__version__ = "([^"\n]+)"', re.MULTILINE)

ASK_LIMIT_S = 15.0
ANSWER_BYTES = 2_000_000
FETCH_LIMIT_S = 1800.0  # several hundred megabytes, the first time
TEST_LIMIT_S = 180.0
HELPER_LIMIT_S = 15.0
POLL_S = 0.25
MAX_FAILURES = 2  # after this many the same version is only tried again when the user asks

INSTALLED = "installed"  # by uv, from the repository above
SOURCE = "source"  # runs from a folder with the code in it
OTHER = "other"


class UpdateError(RuntimeError):
    """Why there is no update now, in words for the user."""


@dataclass(frozen=True)
class Install:
    """How this Freefall got here, which decides how it can be updated."""

    kind: str
    folder: Path  # INSTALLED: uv's environment. SOURCE: the package's folder
    commands: tuple[str, ...] = ()  # the copies of the programs that uv keeps on PATH


# ----------------------------------------------------------------- versions
def parse(version: object) -> tuple[int, ...] | None:
    found = VERSION.fullmatch(version) if isinstance(version, str) else None
    return tuple(map(int, found.groups())) if found else None


def is_newer(version: str, than: str = __version__) -> bool:
    new, old = parse(version), parse(than)
    return new is not None and old is not None and new > old


def version_on_disk(folder: Path) -> str:
    """The version of the code in this folder, which can be newer than the code that is running. "" if unknown."""
    try:
        found = VERSION_LINE.search((folder / "__init__.py").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return found[1] if found else ""


# ----------------------------------------------------------------- GitHub
class _StayOnGitHub(urllib.request.HTTPRedirectHandler):
    """A renamed repository answers with another address of the same service. Nowhere else is followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith(API):
            raise urllib.error.HTTPError(req.full_url, code, "redirected elsewhere", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _ask(address: str) -> bytes:
    opener = urllib.request.build_opener(_StayOnGitHub)
    with opener.open(urllib.request.Request(address, headers=HEADERS), timeout=ASK_LIMIT_S) as answer:
        return answer.read(ANSWER_BYTES)


def latest() -> str | None:
    """The version of the newest release, or None when there is none yet."""
    try:
        tag = json.loads(_ask(LATEST_RELEASE)).get("tag_name")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        busy = exc.code in (403, 429)  # so many questions an hour for everyone behind one internet connection
        raise UpdateError(
            "GitHub is not answering more questions from this connection for now. Try again in an hour."
            if busy
            else f"GitHub answered with an error ({exc.code}). Try again later."
        ) from exc
    except (OSError, ValueError, AttributeError) as exc:  # no connection, or not what a release looks like
        raise UpdateError("GitHub could not be reached. Check the internet connection and try again.") from exc
    version = tag[1:] if isinstance(tag, str) and tag.startswith("v") else None
    if parse(version) is None:
        raise UpdateError("The newest release on GitHub has no version number Freefall understands.")
    return version


# ----------------------------------------------------------------- this install
def folder() -> Path:
    """Freefall's own folder for updates, on this PC only."""
    return (settings.data_dir() if IS_MAC else settings.log_dir().parent) / "updates"


def log_path() -> Path:
    return settings.log_dir() / "update.log"


def find_install() -> Install:
    package = Path(__file__).resolve().parent
    try:
        origin = json.loads(metadata.distribution(PACKAGE).read_text("direct_url.json") or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        return Install(OTHER, package)
    if origin.get("dir_info", {}).get("editable"):
        return Install(SOURCE, package)
    environment = Path(sys.prefix)
    try:  # uv keeps a receipt in the environments it makes for programs
        receipt = tomllib.loads((environment / "uv-receipt.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Install(OTHER, package)
    if not OUR_ADDRESS.match(str(origin.get("url"))) or environment.name != PACKAGE:
        return Install(OTHER, package)  # somebody else's version of Freefall is not replaced by this one
    programs = receipt.get("tool", {}).get("entrypoints", [])
    commands = tuple(str(Path(entry["install-path"])) for entry in programs if entry.get("install-path"))
    return Install(INSTALLED, environment, commands)


def program() -> Path:
    """What the Start menu opens. On a Mac: the app, when setup has made it, else the command."""
    if IS_MAC:
        app = mac_app.place()
        return app if app.is_dir() else Path(sys.prefix) / "bin" / PACKAGE
    return Path(sys.prefix) / "Scripts" / "freefall-win.exe"


def base_python() -> Path:
    """The Python this environment was made from. It is outside the environment, so it can run while that changes."""
    return Path(sys.base_prefix) / ("bin/python3" if IS_MAC else "python.exe")


def find_uv() -> str:
    """uv, by absolute path. Like the planners, it has to be one that nobody but this user or the system can change."""
    home, local, name = Path.home(), os.environ.get("LOCALAPPDATA", ""), "uv" if IS_MAC else "uv.exe"
    places = [shutil.which("uv") or "", home / ".local" / "bin" / name, home / ".cargo" / "bin" / name]
    places += [Path("/opt/homebrew/bin/uv"), Path("/usr/local/bin/uv")] if IS_MAC else []
    places += [Path(local) / "Microsoft" / "WinGet" / "Links" / "uv.exe"] if local else []
    found = [Path(place) for place in places if place and Path(place).is_absolute() and Path(place).is_file()]
    # The Codex app lets its own sandbox write in all of AppData, where uv lives and where it installs Freefall. Where
    # that sandbox can change Freefall itself, turning uv down because of it would protect nothing.
    sandbox_is_in_already = not trust.safe_owner(Path(sys.prefix))
    for uv in found:
        real = uv.resolve()
        places_to_check = {uv.parent, real, real.parent}
        safe = all(trust.safe_owner(p, allow_capabilities=sandbox_is_in_already) for p in places_to_check)
        if safe and real.suffix.lower() == Path(name).suffix:
            return str(uv)
    if found:
        raise UpdateError(f"uv at {found[0]} can be changed by another account, so Freefall will not run it.")
    raise UpdateError(f"uv, which installs Freefall, was not found. How to update by hand: {HOME_PAGE}#updating")


# ----------------------------------------------------------------- trying it out
def source_of(version: str) -> str:
    return f"{PACKAGE} @ {HOME_PAGE}/archive/refs/tags/v{version}.zip"


def install_command(uv: str, version: str, *options: str) -> tuple[str, ...]:
    python = f"{sys.version_info.major}.{sys.version_info.minor}"
    return (uv, "tool", "install", "--no-progress", "--python", python, *options, source_of(version))


def _run(command: tuple[str, ...], env: dict[str, str], limit_s: float, stop: threading.Event) -> str:
    """Run in the background, out of the way of whatever the PC is doing. Returns what it said, also kept in the log."""
    folder().mkdir(parents=True, exist_ok=True)
    log_path().parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out:
        process = subprocess.Popen(
            list(command),
            env=env,
            cwd=folder(),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            **brainproc.in_background(out_of_the_way=True),
        )
        brainproc.step_back(process)
        deadline = time.monotonic() + limit_s
        while process.poll() is None and time.monotonic() < deadline and not stop.is_set():
            time.sleep(POLL_S)
        late = process.poll() is None
        brainproc.stop_process(process)
        out.seek(0)
        said = out.read()
    with log_path().open("a", encoding="utf-8") as kept:
        kept.write(said)
    if late or process.returncode:
        raise UpdateError("it took too long" if late else f"code {process.returncode}")
    return said


def _try_out(python: Path, version: str, stop: threading.Event) -> None:
    """Run the new version's own test. Raises UpdateError when it does not work here."""
    command = (str(python), "-I", "-B", "-X", "utf8", "-m", "freefall_win.selftest")
    try:
        said = _run(command, brainproc.without_secrets(dict(os.environ)), TEST_LIMIT_S, stop)
    except (UpdateError, OSError) as exc:
        raise UpdateError(
            f"Version {version} does not run on this {COMPUTER} ({exc}). Freefall stays as it is."
        ) from exc
    if f"{PACKAGE} {version} {selftest.PASSED}" not in said:
        raise UpdateError(f"What came with version {version} is another version. Freefall stays as it is.")


def is_fetched(version: str) -> bool:
    note = read_json(folder() / update_helper.FETCHED)
    return note.get("version") == version and Path(str(note.get("folder"))).is_dir()


def fetch(version: str, stop: threading.Event) -> None:
    """Install the release beside the one that runs, and try it out there. Afterwards uv has all it needs to install
    it again in seconds without the internet."""
    if is_fetched(version):
        return
    uv = find_uv()
    for old in folder().glob(f"{update_helper.STAGE}*"):
        remove(old)
    folder().mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=update_helper.STAGE, dir=folder()))
    env = brainproc.without_secrets(dict(os.environ))
    env |= {"UV_TOOL_DIR": str(stage), "UV_TOOL_BIN_DIR": str(stage / "bin")}
    try:
        _run(install_command(uv, version), env, FETCH_LIMIT_S, stop)
    except (UpdateError, OSError) as exc:
        raise UpdateError(f"Version {version} could not be downloaded ({exc}). Freefall stays as it is.") from exc
    _try_out(update_helper.python_in(stage / PACKAGE), version, stop)
    write_json(folder() / update_helper.FETCHED, {"version": version, "folder": str(stage)})


def try_source(version: str, stop: threading.Event) -> None:
    """The same test for the code in a source folder, which may be in the middle of a change."""
    _try_out(Path(brainproc.python_executable()), version, stop)


# ----------------------------------------------------------------- changing over
def make_job(version: str, install: Install) -> Job:
    start_again = Job(os.getpid(), version, str(program()), str(log_path()))
    if install.kind != INSTALLED:
        return start_again
    env = {"UV_TOOL_DIR": str(install.folder.parent)}
    env |= {"UV_TOOL_BIN_DIR": str(Path(install.commands[0]).parent)} if install.commands else {}
    kept = brainproc.without_secrets(dict(os.environ))
    return Job(
        start_again.pid,
        version,
        start_again.program,
        start_again.log,
        folder=str(install.folder),
        before=str(install.folder.with_name(f".{PACKAGE}-{secrets.token_hex(4)}")),
        commands=install.commands,
        install=install_command(find_uv(), version, "--offline", "--force"),
        set_env=env,
        drop_env=tuple(name for name in os.environ if name not in kept),
    )


def hand_over(version: str, install: Install) -> subprocess.Popen:
    """Start the helper. It changes nothing before `go`, and goes away when this Freefall closes without that."""
    if not program().exists():
        raise UpdateError(f"There is no {program()} to start again. Quit Freefall and start it the way you did before.")
    folder().mkdir(parents=True, exist_ok=True)
    helper = folder() / Path(update_helper.__file__).name
    try:
        shutil.copyfile(update_helper.__file__, helper)
        make_job(version, install).write(folder() / update_helper.JOB)
        process = subprocess.Popen(
            [str(base_python()), "-I", "-B", "-X", "utf8", str(helper)],
            cwd=folder(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            **brainproc.in_background(),
        )
    except OSError as exc:
        raise UpdateError(f"The update could not start: {exc.strerror or exc}. Freefall stays as it is.") from exc
    too_late = threading.Timer(HELPER_LIMIT_S, process.kill)
    too_late.start()
    ready = process.stdout.readline().decode("ascii", "replace").strip() == update_helper.READY
    too_late.cancel()
    if not ready:
        process.kill()
        raise UpdateError("The update could not start. Freefall stays as it is.")
    return process


def go(helper: subprocess.Popen) -> None:
    """This Freefall closes now: the helper waits for that and then does its work."""
    try:
        helper.stdin.write(f"{update_helper.GO}\n".encode())
        helper.stdin.flush()
    except OSError as exc:
        raise UpdateError("The update could not start. Freefall stays as it is.") from exc


def is_changing_over() -> bool:
    """The helper is at work at this moment, so Freefall must not be opened. It opens it itself."""
    lock = folder() / update_helper.CHANGING
    if not lock.is_file():
        return False
    try:
        held = update_helper.hold(lock)
    except OSError:  # it cannot be opened at all: no sign of a helper
        return False
    if held is not None:
        held.close()
    return held is None


# ----------------------------------------------------------------- after a start
def say_running() -> None:
    """This Freefall is up. A helper that just installed it waits for this, and puts the old one back without it."""
    with contextlib.suppress(OSError):
        folder().mkdir(parents=True, exist_ok=True)
        write_json(folder() / update_helper.RUNNING, {"version": __version__, "pid": os.getpid()})


def gave_up_on(version: str) -> bool:
    """It was put in place and taken back often enough."""
    state = read_json(folder() / update_helper.STATE)
    failures = state.get("failures")
    return state.get("version") == version and isinstance(failures, int) and failures >= MAX_FAILURES


def last_result() -> tuple[str, str] | None:
    """How the last update went (UPDATED or FAILED) and to which version, once: the user is told one time."""
    path = folder() / update_helper.STATE
    state = read_json(path)
    result, version = state.get("result"), state.get("version")
    if state.get("told") is not False or result not in (update_helper.UPDATED, update_helper.FAILED):
        return None
    with contextlib.suppress(OSError):
        write_json(path, state | {"told": True})
    return (result, version) if parse(version) else None
