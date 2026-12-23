"""Keeping the way for the phone open. Tailscale and the server are stand-ins; the thread is real."""

import threading
import time
from typing import ClassVar

import pytest

from freefall_win import phone_link, phone_server, tailnet
from freefall_win.phone_link import OFF, OPEN, PROBLEM, STARTING, LinkState, PhoneLink
from freefall_win.phone_server import Board
from freefall_win.tailnet import Me, TailnetProblem


class FakeShare:
    made: ClassVar[list] = []

    def __init__(self, me, port, local_port):
        self.url, self.open, self.port = f"https://{me.name}:{port}", True, port
        FakeShare.made.append(self)

    def close(self):
        self.open = False


@pytest.fixture
def link(monkeypatch):
    FakeShare.made = []
    monkeypatch.setattr(tailnet, "me", lambda: Me("my-pc.example.ts.net", "someone@example.com"))
    monkeypatch.setattr(tailnet, "pick_port", lambda last: last or 8720)
    monkeypatch.setattr(tailnet, "Share", FakeShare)
    monkeypatch.setattr(phone_link, "_knock", lambda _url: None)
    monkeypatch.setattr(phone_link, "RETRY_S", 0.05)
    monkeypatch.setattr(phone_server, "LOOK_S", 0.01)
    states = []
    made = PhoneLink(Board(), lambda *_call: None, states.append)
    made.states = states
    yield made
    made.close()


def wait_for(true, seconds=10):
    until = time.monotonic() + seconds
    while not true() and time.monotonic() < until:
        time.sleep(0.005)
    assert true()


def phases(link):
    return [state.phase for state in link.states]


def test_the_code_holds_the_address_and_a_key_that_stays_the_same(link, credentials):
    link.open(8733)
    wait_for(lambda: phases(link) == [STARTING, OPEN])

    address, _, key = link.states[-1].address.partition("/#")
    assert address == "https://my-pc.example.ts.net:8733" and link.states[-1].port == 8733
    assert phone_link.KEY.fullmatch(key) and phone_link.key() == key and list(credentials.values()) == [key]
    assert link._server.gate == phone_link.Gate("my-pc.example.ts.net:8733", "someone@example.com", key)
    assert key not in repr(link.states[-1])


def test_switching_it_off_makes_the_code_worthless(link, credentials):
    link.open(0)
    wait_for(lambda: OPEN in phases(link))
    old = link.states[-1].address

    link.shut()
    shut_at_once = link._server is None or link._server.gate is None
    wait_for(lambda: phases(link)[-1] == OFF)
    gone = dict(credentials)
    link.open(0)
    wait_for(lambda: phases(link)[-1] == OPEN)

    assert shut_at_once and gone == {} and not FakeShare.made[0].open
    assert link.states[-1].address != old


def test_off_and_on_again_in_a_moment_gives_a_new_code_that_works(link):
    link.open(0)
    wait_for(lambda: OPEN in phases(link))
    old = link.states[-1].address

    link.shut()
    link.open(0)
    wait_for(lambda: phases(link)[-1] == OPEN and link.states[-1].address != old)

    assert link._server.gate is not None and link._share.open


def test_switched_off_while_tailscale_is_still_busy_nobody_gets_in(link, monkeypatch, credentials):
    busy, go_on, knocked = threading.Event(), threading.Event(), []

    def slow_share(*wanted):
        busy.set()
        go_on.wait(10)
        return FakeShare(*wanted)

    monkeypatch.setattr(tailnet, "Share", slow_share)
    monkeypatch.setattr(phone_link, "_knock", lambda _url: knocked.append(link._server.gate))
    credentials["Freefall for Windows: phone"] = "o" * 43
    link.open(0)
    assert busy.wait(10)

    link.shut()
    kept = dict(credentials)
    go_on.set()
    wait_for(lambda: phases(link)[-1] == OFF)

    assert kept == {} == credentials and knocked == [] and not FakeShare.made[0].open


def test_the_code_is_worthless_even_when_freefall_quits_right_after(link, monkeypatch, credentials):
    held, go_on = threading.Event(), threading.Event()
    monkeypatch.setattr(phone_link, "_knock", lambda _url: (held.set(), go_on.wait(10)))
    link.open(0)
    assert held.wait(10) and len(credentials) == 1

    link.shut()
    go_on.set()
    link.close()

    assert credentials == {}


def test_a_key_that_cannot_be_removed_is_written_over(monkeypatch, credentials):
    old = phone_link.key()

    def refuse(_target):
        raise phone_link.credentials.CredentialError("Access is denied.")

    monkeypatch.setattr(phone_link.credentials, "remove", refuse)
    phone_link.forget_key()

    assert phone_link.key() != old


def test_it_tries_again_by_itself_and_the_message_stays_until_it_works(link, monkeypatch):
    works = threading.Event()

    def me():
        if not works.is_set():
            raise TailnetProblem(tailnet.SWITCHED_OFF)
        return Me("my-pc.example.ts.net", "someone@example.com")

    monkeypatch.setattr(tailnet, "me", me)
    link.open(0)
    wait_for(lambda: PROBLEM in phases(link))
    time.sleep(0.2)  # some more tries
    told = phases(link)
    works.set()
    wait_for(lambda: OPEN in phases(link))

    assert told == [STARTING, PROBLEM] and link.states[1].problem == tailnet.SWITCHED_OFF


def test_when_tailscale_goes_away_the_way_is_opened_again_with_the_same_code(link):
    link.open(0)
    wait_for(lambda: OPEN in phases(link))
    address = link.states[-1].address

    FakeShare.made[0].open = False
    wait_for(lambda: len(FakeShare.made) == 2 and phases(link)[-1] == OPEN)

    assert link.states[-1].address == address


def test_closing_freefall_keeps_the_code_and_leaves_nothing_open(link, credentials):
    link.open(0)
    wait_for(lambda: OPEN in phases(link))

    link.close()

    assert not FakeShare.made[0].open and link._server is None and len(credentials) == 1
    assert not link._thread.is_alive()


def test_a_phone_is_here_while_it_keeps_asking(link):
    before = link.phone_is_here
    link.open(0)
    wait_for(lambda: OPEN in phases(link))
    link._server.last_seen = time.monotonic()

    assert not before and link.phone_is_here
    link._server.last_seen -= phone_link.SEEN_FOR_S + 1
    assert not link.phone_is_here


def test_the_first_state_is_off():
    assert LinkState().phase == OFF and LinkState().address == ""
