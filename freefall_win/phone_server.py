"""The small web server the phone talks to. It listens on this PC only; Tailscale passes the phone's calls on to it.

Whoever gets through can use this PC, so each call has to pass three checks: it came to our own address, from a device
signed in to the same Tailscale account as this PC, and it knows the key from the QR code. The page itself holds
nothing secret and needs no key. The key is in the part of the address after "#", which no browser sends anywhere.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from email.errors import MessageError
from email.header import decode_header, make_header
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .brainproc import HOST
from .voice import BYTES_PER_SAMPLE, MAX_TALK_S, RATE_HZ
from .words import COMPUTER

log = logging.getLogger("freefall_win")

# What the phone may ask for, handed on to the controller.
TALKING, SOUND, STOP, ANSWER = "talking", "sound", "stop", "answer"

PAGE = Path(__file__).parent / "phone_page"
FILES = {
    "/": ("page.html", "text/html; charset=utf-8"),
    "/page.css": ("page.css", "text/css; charset=utf-8"),
    "/page.js": ("page.js", "text/javascript; charset=utf-8"),
    "/sound.js": ("sound.js", "text/javascript; charset=utf-8"),
    "/recorder.js": ("recorder.js", "text/javascript; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
}
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
ACCOUNT_HEADER = "Tailscale-User-Login"  # Tailscale sets it itself and drops one that a caller sends
MAX_SOUND = int(MAX_TALK_S * RATE_HZ) * BYTES_PER_SAMPLE
MAX_SMALL = 1024
MAX_CALLS = 16  # at once: each one has a thread
LOOK_S = 0.5  # how often it looks whether it should stop
THROW_AWAY_S = 2.0  # for the rest of a call that is refused
CALL_TIMEOUT_S = 30.0  # for a phone that stops in the middle of a sentence
WATCH_S = 20.0  # how long a phone waits for news before it asks again
WRONG_KEYS, SOUNDS = (20, 60.0), (40, 60.0)  # this many in so many seconds
OTHER_ACCOUNT = f"This phone is signed in to another Tailscale account than the {COMPUTER}."


class Board:
    """What the card on the PC shows, for the phone to read. Every change has a number."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._number, self._card = int(time.time()), {}  # a phone may still have a number from before a restart

    def put(self, card: dict) -> None:
        with self._changed:
            if card != self._card:
                self._number, self._card = self._number + 1, card
                self._changed.notify_all()

    def read(self, after: int, wait_s: float) -> dict:
        """The card, as soon as it is another one than number `after`, or when the time is up."""
        with self._changed:
            self._changed.wait_for(lambda: self._number != after, wait_s)
            return {"number": self._number, "card": self._card}

    def let_go(self) -> None:
        """Answer everyone who waits."""
        with self._changed:
            self._number += 1
            self._changed.notify_all()


class Limit:
    """No more than so many in so many seconds."""

    def __init__(self, times: int, seconds: float) -> None:
        self._times, self._seconds = times, seconds
        self._seen: deque[float] = deque()
        self._lock = threading.Lock()

    @property
    def reached(self) -> bool:
        with self._lock:
            while self._seen and time.monotonic() - self._seen[0] > self._seconds:
                self._seen.popleft()
            return len(self._seen) >= self._times

    def count(self) -> None:
        with self._lock:
            self._seen.append(time.monotonic())


@dataclass(frozen=True)
class Gate:
    """Who may come in: calls to this address, from this account, with this key."""

    host: str
    account: str
    key: str = field(repr=False)

    def knows(self, header: str) -> bool:
        given = header.removeprefix("Bearer ").encode("utf-8", errors="replace")
        return bool(self.key) and hmac.compare_digest(given, self.key.encode())


def page_file(name: str) -> bytes:
    """A file of the page. What it calls the computer is written "PC"."""
    content = (PAGE / name).read_bytes()
    return content.replace(b"your PC", f"your {COMPUTER}".encode()) if name.endswith((".html", ".js")) else content


def missing_files() -> list[str]:
    return [name for name, _kind in FILES.values() if not (PAGE / name).is_file()]


def _account(header: str) -> str:
    """The account in the header. Tailscale encodes a name that has more than plain letters in it."""
    try:
        return str(make_header(decode_header(header))).strip().lower()
    except (MessageError, LookupError, ValueError):
        return ""


class PhoneServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, board: Board, on_call: Callable[[str, object], None]) -> None:
        super().__init__((HOST, 0), Call)
        self.board, self.on_call = board, on_call
        self.gate: Gate | None = None  # nobody gets in before there is one
        self.last_seen = -math.inf  # when the phone last asked for something, with the right key
        self.wrong_keys, self.sounds = Limit(*WRONG_KEYS), Limit(*SOUNDS)
        self._places = threading.BoundedSemaphore(MAX_CALLS)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def start(self) -> None:
        threading.Thread(target=self.serve_forever, args=(LOOK_S,), name="freefall-phone-server", daemon=True).start()

    def stop(self) -> None:
        self.gate = None
        self.board.let_go()
        self.shutdown()
        self.server_close()

    def process_request(self, request, client_address) -> None:
        if not self._places.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._places.release()

    def handle_error(self, request, client_address) -> None:
        log.info("phone: a call broke off")  # the phone went away, or is out of reach


class Call(BaseHTTPRequestHandler):
    """One connection. Nothing about a call is logged but that it was refused, and why."""

    server: PhoneServer
    protocol_version = "HTTP/1.1"
    timeout = CALL_TIMEOUT_S
    server_version, sys_version = "Freefall", ""

    def log_message(self, *_args) -> None:
        pass

    def do_GET(self) -> None:
        path, _, query = self.path.partition("?")
        if not self._from_a_device_of_ours():
            return
        if path in FILES:
            name, kind = FILES[path]
            self._send(HTTPStatus.OK, page_file(name), kind)
        elif path == "/card":
            if self._knows_the_key():
                number = query.removeprefix("after=")
                after = int(number) if number.isdecimal() and len(number) < 12 else 0
                self._tell(HTTPStatus.OK, self.server.board.read(after, WATCH_S))
        else:
            self._refuse(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if not self._from_a_device_of_ours() or not self._knows_the_key():
            return
        match self.path:
            case "/talking":
                self._take(MAX_SMALL, lambda body: (TALKING, body == b"on"))
            case "/sound":
                if self.server.sounds.reached:
                    self._refuse(HTTPStatus.TOO_MANY_REQUESTS)
                    return
                self.server.sounds.count()
                self._take(MAX_SOUND, lambda body: (SOUND, body[: len(body) // BYTES_PER_SAMPLE * BYTES_PER_SAMPLE]))
            case "/stop":
                self._take(MAX_SMALL, lambda _body: (STOP, None))
            case "/answer":
                self._take(MAX_SMALL, _answer)
            case _:
                self._refuse(HTTPStatus.NOT_FOUND)

    # ------------------------------------------------------------- who is it
    def _from_a_device_of_ours(self) -> bool:
        gate = self.server.gate
        if gate is None or self.headers.get("Host", "").lower() != gate.host:
            self._refuse(HTTPStatus.MISDIRECTED_REQUEST, unread=False)
        elif _account(self.headers.get(ACCOUNT_HEADER, "")) != gate.account:
            log.info("phone: refused a device of another account")
            self._refuse(HTTPStatus.FORBIDDEN, OTHER_ACCOUNT, unread=False)
        else:
            return True
        return False

    def _knows_the_key(self) -> bool:
        gate = self.server.gate
        if gate is not None and gate.knows(self.headers.get("Authorization", "")):
            self.server.last_seen = time.monotonic()
            return True  # however many wrong keys there were: guessing must not lock the user's own phone out
        if self.server.wrong_keys.reached:
            self._refuse(HTTPStatus.TOO_MANY_REQUESTS, unread=False)
        else:
            self.server.wrong_keys.count()
            log.info("phone: refused a call without the right key")
            self._refuse(HTTPStatus.UNAUTHORIZED)
        return False

    # ------------------------------------------------------------- in and out
    def _take(self, most: int, read: Callable[[bytes], tuple[str, object]]) -> None:
        """Read what was sent, if it says how long it is and that is not too long, and hand it on."""
        length = self.headers.get("Content-Length", "")
        if "Transfer-Encoding" in self.headers or not length.isdecimal():
            self._refuse(HTTPStatus.LENGTH_REQUIRED)
            return
        if len(length) > 9 or int(length) > most:
            self._refuse(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return
        body = self.rfile.read(int(length))
        if len(body) != int(length):
            self.close_connection = True
            return  # it broke off: half a sentence is not a request
        try:
            call = read(body)
        except (ValueError, TypeError):
            self._refuse(HTTPStatus.BAD_REQUEST, unread=False)
            return
        self.server.on_call(*call)
        self._tell(HTTPStatus.ACCEPTED, {})

    def _tell(self, status: HTTPStatus, answer: dict) -> None:
        self._send(status, json.dumps(answer).encode(), "application/json")

    def _refuse(self, status: HTTPStatus, why: str = "", *, unread: bool = True) -> None:
        if unread:
            self._throw_away()
        self._send(status, (why or status.phrase).encode(), "text/plain; charset=utf-8")

    def _throw_away(self) -> None:
        """Read what still comes with a refused call, for a moment: a connection closed on top of it would take the
        answer away with it."""
        length = self.headers.get("Content-Length", "")
        left = min(int(length), MAX_SOUND) if length.isdecimal() and len(length) < 10 else 0
        until = time.monotonic() + THROW_AWAY_S
        self.connection.settimeout(THROW_AWAY_S)
        with contextlib.suppress(OSError):  # it sends no more: then there is nothing to wait for
            while left > 0 and time.monotonic() < until and (piece := self.rfile.read1(min(left, 65536))):
                left -= len(piece)

    def _send(self, status: HTTPStatus, body: bytes, kind: str) -> None:
        """Answer, and end the connection. Tailscale would use it for the next caller too, and whatever this one had
        sent beyond its call would then be read as the start of that one's, and count as theirs."""
        self.close_connection = True
        self.send_response(status)
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


def _answer(body: bytes) -> tuple[str, object]:
    """The answer to a question on the card, and to which one."""
    said = json.loads(body)
    if not isinstance(said, dict) or not isinstance(said.get("id"), str) or not isinstance(said.get("yes"), bool):
        raise TypeError("not an answer")
    return ANSWER, (said["id"], said["yes"])
