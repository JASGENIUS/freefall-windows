"""The way in for the phone: Tailscale, the user's own private network.

A phone only lets a page use its microphone over HTTPS. Tailscale gives this PC a name with a real certificate that
only devices in the same network can reach, and says which account each request comes from. The address is there for as
long as the `tailscale serve` process started here runs. Nothing is written to Tailscale's settings, and the other
things this PC serves are left alone.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from . import leash
from .brainproc import HOST, in_background, python_executable, stop_process, without_secrets
from .system import trust
from .words import COMPUTER, IS_MAC, SYSTEM

log = logging.getLogger("freefall_win")

PORTS = range(8720, 8760)  # which one the address has; the one used last time goes first
ASK_TIMEOUT_S = 10.0
SHARE_TIMEOUT_S = 20.0
POLL_S = 0.1
RUNNING = "Running"
DOWNLOAD = "https://tailscale.com/download"
DNS_PAGE = "https://login.tailscale.com/admin/dns"
CONSENT = re.compile(r"https://login\.tailscale\.com/[A-Za-z0-9/?=&._-]{1,200}")
NAME = re.compile(r"[a-z0-9-]{1,63}(\.[a-z0-9-]{1,63}){1,8}")

MISSING = (
    f"Tailscale is not on this {COMPUTER}. Install it here and on your phone, and sign in to the same account on both."
)
SWITCHED_OFF = (
    f"Tailscale is off or signed out on this {COMPUTER}. Open it from the icons "
    f"{'at the top of the screen' if IS_MAC else 'next to the clock'} and connect."
)
NO_HTTPS = "Your Tailscale network has no HTTPS yet. Turn on MagicDNS and HTTPS Certificates on its DNS page."
NOT_ALLOWED = "Tailscale asks you to allow this once. Open the page, allow it, and come back."


class TailnetProblem(RuntimeError):
    """The phone cannot get in. The message is for the user, and `page` is where they can do something about it."""

    def __init__(self, message: str, page: str = "") -> None:
        super().__init__(message)
        self.page = page


@dataclass(frozen=True)
class Me:
    """This PC in the network: its name, and the account it is signed in to."""

    name: str
    account: str


# Its app from the App Store or the website, and the command line version that Homebrew installs.
MAC_PROGRAMS = (
    "/Applications/Tailscale.app/Contents/MacOS/Tailscale",
    "/opt/homebrew/bin/tailscale",
    "/usr/local/bin/tailscale",
)


def _mac_program() -> Path:
    """Tailscale's own program, when nobody but this user or an administrator can change it."""
    for place in map(Path, MAC_PROGRAMS):
        real = place.resolve()
        if place.is_file() and all(trust.safe_owner(part) for part in {place.parent, real, real.parent}):
            return place
    raise TailnetProblem(MISSING, DOWNLOAD)


def _environment() -> dict[str, str]:
    """On a Mac the app and the command line program are one. This says which is meant."""
    return without_secrets(dict(os.environ)) | ({"TAILSCALE_BE_CLI": "1"} if IS_MAC else {})


def program() -> Path:
    """Tailscale's own program, only from the folder that takes an administrator to write to."""
    if IS_MAC:
        return _mac_program()
    folder = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    found = Path(folder) / "Tailscale" / "tailscale.exe"
    if sys.platform != "win32" or not found.is_file():
        raise TailnetProblem(MISSING, DOWNLOAD)
    return found


def _ask(*words: str) -> dict:
    """What `tailscale` answers, as it writes it for programs."""
    try:
        done = subprocess.run(
            [str(program()), *words, "--json"],
            capture_output=True,
            timeout=ASK_TIMEOUT_S,
            stdin=subprocess.DEVNULL,
            env=_environment(),
            check=False,
            **in_background(),
        )
        answer = json.loads(done.stdout or b"{}")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        log.info("phone: tailscale %s did not answer (%s)", words[0], type(exc).__name__)
        raise TailnetProblem(SWITCHED_OFF) from None
    return answer if isinstance(answer, dict) else {}


def me() -> Me:
    status = _ask("status")
    if status.get("BackendState") != RUNNING:
        raise TailnetProblem(SWITCHED_OFF)
    try:
        this_pc = status["Self"]
        name = str(this_pc["DNSName"]).rstrip(".").lower()
        account = str(status["User"][str(this_pc["UserID"])]["LoginName"]).strip().lower()
    except (KeyError, TypeError):
        raise TailnetProblem(SWITCHED_OFF) from None
    if not status.get("CertDomains") or NAME.fullmatch(name) is None:
        raise TailnetProblem(NO_HTTPS, DNS_PAGE)
    if not account:
        raise TailnetProblem(SWITCHED_OFF)
    return Me(name, account)


def _served(found: object) -> set[int]:
    """The ports in what `tailscale serve status` says, wherever they stand in it."""
    if not isinstance(found, dict):
        return set()
    ports = {int(port) for port in found.get("TCP") or {} if str(port).isdigit()}
    for running in (found.get("Foreground") or {}).values():
        ports |= _served(running)
    return ports


def _is_free(port: int) -> bool:
    """No program on this PC listens there. Tailscale would take its calls from the network."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((HOST, port)) != 0


def pick_port(last: int, served: Iterable[int] | None = None) -> int:
    """The port for the address: the same as last time if it can be, so that the phone finds its page again."""
    taken = set(_served(_ask("serve", "status")) if served is None else served)
    for port in dict.fromkeys((*((last,) if last in PORTS else ()), *PORTS)):
        if port not in taken and _is_free(port):
            return port
    raise TailnetProblem(f"Every address Freefall could use on this {COMPUTER} is taken by another program.")


class Share:
    """A local port, open to the user's own devices under https://NAME:PORT until `close`."""

    def __init__(self, me: Me, port: int, local_port: int) -> None:
        self.url = f"https://{me.name}:{port}"
        self._lines: list[str] = []
        try:
            self._process = subprocess.Popen(
                [*_on_a_leash(), str(program()), "serve", f"--https={port}", f"http://{HOST}:{local_port}"],
                stdin=subprocess.PIPE if IS_MAC else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=_environment(),
                **in_background(),
            )
        except OSError as exc:
            raise TailnetProblem(f"Tailscale could not be started: {exc.strerror or exc}") from exc
        self._leash: object | None = None
        threading.Thread(target=self._read, name="freefall-tailscale", daemon=True).start()
        try:
            self._leash = _leash(self._process)
            self._wait_until_open()
        except TailnetProblem:
            self.close()
            raise

    def _read(self) -> None:
        for line in self._process.stdout or ():
            if len(self._lines) < 50:  # it says what matters at the start
                self._lines.append(line.strip())

    def _wait_until_open(self) -> None:
        until = time.monotonic() + SHARE_TIMEOUT_S
        while time.monotonic() < until:
            said = "\n".join(self._lines)
            if self.url in said:
                return
            if asked := CONSENT.search(said):
                raise TailnetProblem(NOT_ALLOWED, asked[0])
            if self._process.poll() is not None:
                raise TailnetProblem(f"Tailscale did not open the way for your phone. {said[-200:]}".strip())
            time.sleep(POLL_S)
        raise TailnetProblem("Tailscale did not answer in time.")

    @property
    def open(self) -> bool:
        return self._process.poll() is None

    def close(self) -> None:
        stop_process(self._process)
        self._leash = None


def _on_a_leash() -> list[str]:
    """What stands before the command on a Mac (leash.py). Windows ties the two together afterwards."""
    return [python_executable(), "-I", str(Path(leash.__file__))] if IS_MAC else []


def _leash(process: subprocess.Popen) -> object | None:
    """Ties the process to this one: Windows ends it when Freefall is gone, also after a crash. Without that, Tailscale
    would go on passing the phone's calls to a port that any other program could have by then."""
    if sys.platform != "win32":
        return None
    import pywintypes
    import win32job

    try:
        job = win32job.CreateJobObject(None, "")
        limits = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"] = win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, limits)
        win32job.AssignProcessToJobObject(job, int(process._handle))
    except pywintypes.error as exc:
        raise TailnetProblem(f"{SYSTEM} would not tie Tailscale to Freefall (error {exc.winerror}).") from exc
    return job
