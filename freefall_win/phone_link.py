"""Keeps the way open for the phone while the user wants it: the server here, and the address Tailscale gives it.

It all happens on a thread of its own, because Tailscale can take seconds to answer. When Tailscale isn't there yet
(the PC has just started) or goes away, this tries again by itself.
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from . import credentials, tailnet
from .phone_server import Board, Gate, PhoneServer
from .words import PRODUCT

log = logging.getLogger("freefall_win")

KEY_NAME = f"{PRODUCT}: phone"
KEY = re.compile(r"[A-Za-z0-9_-]{43}")
RETRY_S = 15.0
KNOCK_TIMEOUT_S = 30.0  # the first time, Tailscale has to fetch a certificate
CLOSE_TIMEOUT_S = 8.0
SEEN_FOR_S = 45.0  # a phone with the page open asks at least this often
OFF, STARTING, OPEN, PROBLEM = "off", "starting", "open", "problem"


@dataclass(frozen=True)
class LinkState:
    phase: str = OFF
    address: str = field(default="", repr=False)  # with the key in it: whoever has this can use the PC
    port: int = 0
    problem: str = ""
    page: str = ""  # where the user can do something about the problem


def key() -> str:
    """The key the phone has to know. Made when there is none, and kept, so that one scan is enough."""
    kept = credentials.read(KEY_NAME)
    return kept if KEY.fullmatch(kept) else _make_key()


def _make_key() -> str:
    made = secrets.token_urlsafe(32)
    try:
        credentials.save(KEY_NAME, "phone", made, f"What a phone shows to use {PRODUCT}")
    except credentials.CredentialError as exc:
        log.warning("phone: the key could not be kept (%s): the code has to be scanned again after a restart", exc)
    return made


def forget_key() -> None:
    """Make the code that was scanned worthless."""
    try:
        credentials.remove(KEY_NAME)
    except credentials.CredentialError as exc:
        log.warning("phone: the old key could not be removed (%s): it is written over", exc)
        _make_key()


class PhoneLink:
    def __init__(
        self, board: Board, on_call: Callable[[str, object], None], on_state: Callable[[LinkState], None]
    ) -> None:
        self._board, self._on_call, self._on_state = board, on_call, on_state
        self._wanted, self._port = False, 0
        self._forget = False  # switched off since the thread last looked
        self._closing = False
        self._turn = threading.Lock()  # letting the phone in, and shutting it out, never at the same time
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._server: PhoneServer | None = None
        self._share: tailnet.Share | None = None
        self._state = LinkState()

    @property
    def phone_is_here(self) -> bool:
        """A phone has the page open."""
        server = self._server
        return server is not None and time.monotonic() - server.last_seen < SEEN_FOR_S

    def open(self, port: int) -> None:
        """Let the phone in, at this port if it is still free."""
        self._wanted, self._port = True, port
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, name="freefall-phone", daemon=True)
            self._thread.start()
        self._wake.set()

    def shut(self) -> None:
        """Nobody gets in any more, and the code that was scanned is worth nothing."""
        with self._turn:
            self._wanted, self._forget = False, True
            self._lock_out()  # at once, whatever the thread is waiting for
            forget_key()
        self._wake.set()

    def close(self) -> None:
        """Freefall ends. The phone finds its way back when it starts again."""
        with self._turn:
            self._closing = True
            self._lock_out()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(CLOSE_TIMEOUT_S)

    def _lock_out(self) -> None:
        server = self._server
        if server is not None:
            server.gate = None

    # ------------------------------------------------------------- on the thread
    def _work(self) -> None:
        while not self._closing:
            self._wake.clear()
            if self._forget:  # also when it is on again by now: the old code stays worthless
                self._forget = False
                self._take_down()
            if self._share is not None and not self._share.open:
                self._take_down()
            if not self._wanted:
                self._tell(LinkState())
            elif self._share is None:
                self._put_up()
            self._wake.wait(RETRY_S if self._wanted else None)
        self._take_down()

    def _put_up(self) -> None:
        if self._state.phase != PROBLEM:  # trying again behind a message: leave it there to be read
            self._tell(LinkState(STARTING))
        try:
            me = tailnet.me()
            port = tailnet.pick_port(self._port)
            server = self._server = PhoneServer(self._board, self._on_call)
            server.start()
            self._share = tailnet.Share(me, port, server.port)
        except tailnet.TailnetProblem as exc:
            self._take_down()
            self._tell(LinkState(PROBLEM, problem=str(exc), page=exc.page))
            return
        except OSError as exc:
            self._take_down()
            self._tell(LinkState(PROBLEM, problem=f"The way for your phone could not be opened: {exc.strerror or exc}"))
            return
        with self._turn:
            if self._forget or self._closing:  # switched off meanwhile: the loop takes it down
                return
            secret = key()
            server.gate = Gate(f"{me.name}:{port}", me.account, secret)
        _knock(self._share.url)
        if self._forget or self._closing:
            return
        self._port = port
        log.info("phone: open")
        self._tell(LinkState(OPEN, f"{self._share.url}/#{secret}", port))

    def _take_down(self) -> None:
        share, self._share = self._share, None
        server, self._server = self._server, None
        if share is not None:
            share.close()
        if server is not None:
            server.stop()
            log.info("phone: closed")

    def _tell(self, state: LinkState) -> None:
        if state != self._state and not self._closing:
            self._state = state
            self._on_state(state)


def _knock(url: str) -> None:
    """Fetch the page once, the way the phone will. Tailscale gets its certificate on the first call, and the phone
    would have to wait for that. When it fails here the phone may still get through, so it is only noted."""
    try:
        with urllib.request.urlopen(url, timeout=KNOCK_TIMEOUT_S) as answer:
            answer.read()
    except (urllib.error.URLError, OSError) as exc:
        log.info("phone: this PC cannot reach its own address (%s)", type(exc).__name__)
