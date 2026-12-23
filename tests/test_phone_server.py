"""Who gets in from the phone, and what they can ask for. The server is real, on this PC only."""

import contextlib
import http.client
import json
import socket
import threading
import time
from email.header import Header

import pytest

from freefall_win import phone_server
from freefall_win.phone_server import ANSWER, SOUND, STOP, TALKING, Board, Gate, Limit, PhoneServer

HOST, ACCOUNT, KEY = "my-pc.example.ts.net:8720", "someone@example.com", "k" * 43
GOOD = {"Host": HOST, "Tailscale-User-Login": "Someone@example.com", "Authorization": f"Bearer {KEY}"}


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(phone_server, "LOOK_S", 0.01)
    calls = []
    running = PhoneServer(Board(), lambda what, payload: calls.append((what, payload)))
    running.calls = calls
    running.gate = Gate(HOST, ACCOUNT, KEY)
    running.start()
    yield running
    running.stop()


def ask(server, path, body=None, headers=GOOD, method=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    try:
        connection.request(method or ("GET" if body is None else "POST"), path, body, headers)
        answer = connection.getresponse()
        return answer.status, answer.read(), answer.headers
    finally:
        connection.close()


def without(name):
    return {key: value for key, value in GOOD.items() if key != name}


@pytest.mark.parametrize("path", phone_server.FILES)
def test_the_page_opens_without_the_key_and_may_only_load_from_this_pc(server, path):
    status, body, headers = ask(server, path, headers=without("Authorization"))

    assert status == 200 and body and KEY.encode() not in body
    assert "default-src 'none'" in headers["Content-Security-Policy"] and "unsafe" not in str(headers)
    assert headers["Cache-Control"] == "no-store" and headers["X-Content-Type-Options"] == "nosniff"


@pytest.mark.parametrize(
    "headers, status",
    [
        (without("Authorization"), 401),
        (GOOD | {"Authorization": f"Bearer {'x' * 43}"}, 401),
        (GOOD | {"Authorization": "Bearer "}, 401),
        (GOOD | {"Authorization": f"Bearer {KEY}x"}, 401),
        (without("Tailscale-User-Login"), 403),  # from the open internet, or past Tailscale
        (GOOD | {"Tailscale-User-Login": "other@example.com"}, 403),
        (GOOD | {"Host": "127.0.0.1"}, 421),  # a page in this PC's own browser
        (GOOD | {"Host": "evil.example:8720"}, 421),
    ],
)
def test_nothing_happens_for_anyone_else(server, monkeypatch, headers, status):
    monkeypatch.setattr(phone_server, "THROW_AWAY_S", 0.2)
    refused = [ask(server, path, b"on", headers)[0] for path in ("/sound", "/talking", "/stop", "/answer")]

    assert refused == [status] * 4 and ask(server, "/card", headers=headers)[0] == status
    assert server.calls == [] and server.last_seen < 0


def test_before_there_is_a_gate_and_after_it_is_shut_nobody_gets_in(server):
    server.gate = None

    assert ask(server, "/")[0] == 421 and ask(server, "/stop", b"")[0] == 421 and server.calls == []


def test_an_empty_key_lets_nobody_in():
    assert not Gate(HOST, ACCOUNT, "").knows("Bearer ") and KEY not in repr(Gate(HOST, ACCOUNT, KEY))


def test_what_the_phone_asks_for_is_handed_on(server):
    statuses = [
        ask(server, path, body)[0]
        for path, body in (
            ("/talking", b"on"),
            ("/talking", b"off"),
            ("/sound", b"\x01\x02\x03\x04\x05"),
            ("/stop", b""),
            ("/answer", json.dumps({"id": "c1", "yes": True}).encode()),
        )
    ]

    assert statuses == [202] * 5
    assert server.calls == [
        (TALKING, True),
        (TALKING, False),
        (SOUND, b"\x01\x02\x03\x04"),  # whole samples only
        (STOP, None),
        (ANSWER, ("c1", True)),
    ]


@pytest.mark.parametrize(
    "body", [b"", b"no", b"[]", b'{"id": 1, "yes": true}', b'{"id": "c1", "yes": "true"}', b"\xff"]
)
def test_what_is_no_answer_is_refused(server, body):
    assert ask(server, "/answer", body)[0] == 400 and server.calls == []


def test_too_much_or_of_unknown_length_is_not_read(server, monkeypatch):
    monkeypatch.setattr(phone_server, "THROW_AWAY_S", 0.05)  # nothing of it ever comes
    too_long = ask(server, "/sound", b"", GOOD | {"Content-Length": str(phone_server.MAX_SOUND + 1)})[0]
    huge = ask(server, "/sound", b"", GOOD | {"Content-Length": "9" * 5000})[0]
    negative = ask(server, "/sound", b"", GOOD | {"Content-Length": "-1"})[0]
    in_pieces = ask(server, "/sound", b"", GOOD | {"Transfer-Encoding": "chunked"})[0]

    assert (too_long, huge, negative, in_pieces) == (413, 413, 411, 411) and server.calls == []


def test_half_a_sentence_is_not_a_request(server):
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    connection.putrequest("POST", "/sound", skip_host=True)
    for name, value in (GOOD | {"Content-Length": "4000"}).items():
        connection.putheader(name, value)
    connection.endheaders(b"\x00" * 100)
    connection.sock.shutdown(1)  # the phone is out of reach
    connection.sock.recv(1000)
    connection.close()

    assert server.calls == []


@pytest.mark.parametrize("path", ["/../settings.json", "/page.py", "/phone_page/page.js", "/%2e%2e/voice.py"])
def test_nothing_but_the_page_can_be_fetched(server, path):
    assert ask(server, path)[0] == 404


def test_a_refused_sentence_still_hears_why(server):
    sentence = b"\x00" * phone_server.MAX_SOUND

    assert ask(server, "/sound", sentence, GOOD | {"Authorization": "Bearer guess"})[0] == 401 and server.calls == []


def test_guessing_the_key_ends_after_some_tries(server, monkeypatch):
    server.wrong_keys = Limit(3, 60.0)
    wrong = GOOD | {"Authorization": "Bearer guess"}

    assert [ask(server, "/stop", b"", wrong)[0] for _ in range(4)] == [401, 401, 401, 429]
    assert ask(server, "/stop", b"")[0] == 202  # and never shuts the user's own phone out


def test_what_follows_a_call_does_not_become_the_start_of_the_next_one(server):
    """Tailscale keeps connections for whoever comes next: a stranger's leftovers must not get the phone's key."""
    ours = f"Host: {HOST}\r\nTailscale-User-Login: {ACCOUNT}\r\n"
    hidden = f"POST /stop HTTP/1.1\r\n{ours}Content-Length: 0\r\nX-Pad: "
    stranger = f"GET / HTTP/1.1\r\n{ours}Content-Length: {len(hidden)}\r\n\r\n{hidden}"
    phone = f"GET /card?after=0 HTTP/1.1\r\n{ours}Authorization: Bearer {KEY}\r\n\r\n"
    with socket.create_connection(("127.0.0.1", server.port), 5) as shared, contextlib.suppress(ConnectionError):
        shared.sendall(stranger.encode())
        time.sleep(0.1)
        shared.sendall(phone.encode())
        while shared.recv(65536):
            pass

    assert server.calls == [] and server.last_seen < 0


@pytest.mark.parametrize("body", [None, b""])
def test_every_answer_ends_its_connection(server, body):
    assert ask(server, "/" if body is None else "/stop", body)[2]["Connection"] == "close"


def test_an_account_with_other_letters_gets_in(server):
    server.gate = Gate(HOST, "jörg@example.com", KEY)
    encoded = Header("Jörg@example.com", "utf-8").encode()

    assert ask(server, "/stop", b"", GOOD | {"Tailscale-User-Login": encoded})[0] == 202
    assert ask(server, "/stop", b"", GOOD | {"Tailscale-User-Login": "=?no-such?b?AAAA?="})[0] == 403


def test_a_limit_forgets_what_is_long_ago(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(phone_server.time, "monotonic", lambda: now[0])
    limit = Limit(2, 60.0)
    limit.count()
    limit.count()
    full = limit.reached
    now[0] += 61

    assert full and not limit.reached


def test_the_phone_hears_of_a_change_at_once(server):
    server.board.put({"title": "Thinking"})
    first = json.loads(ask(server, "/card?after=0")[1])
    heard = []
    waiting = threading.Thread(
        target=lambda: heard.append(json.loads(ask(server, f"/card?after={first['number']}")[1]))
    )
    waiting.start()
    time.sleep(0.05)
    before = list(heard)

    server.board.put({"title": "Clicking"})
    waiting.join(5)

    assert first["card"] == {"title": "Thinking"} and before == []
    assert heard[0]["card"] == {"title": "Clicking"} and heard[0]["number"] > first["number"]


def test_the_same_card_again_is_no_news():
    board = Board()
    board.put({"title": "Done"})
    number = board.read(0, 0)["number"]

    board.put({"title": "Done"})

    assert board.read(number, 0) == {"number": number, "card": {"title": "Done"}}


def test_shutting_down_does_not_wait_for_a_phone_that_waits(server):
    number = json.loads(ask(server, "/card")[1])["number"]
    waiting = threading.Thread(target=lambda: ask(server, f"/card?after={number}"))
    waiting.start()
    time.sleep(0.05)

    server.board.let_go()
    waiting.join(5)

    assert not waiting.is_alive()


def test_more_callers_than_there_are_places_are_turned_away(server, monkeypatch):
    server._places = threading.BoundedSemaphore(1)
    number = json.loads(ask(server, "/card")[1])["number"]
    until = time.monotonic() + 5
    while not server._places.acquire(blocking=False) and time.monotonic() < until:
        time.sleep(0.01)  # the first call has to be all over
    # its place is taken by this test now

    with pytest.raises((http.client.HTTPException, ConnectionError)):
        ask(server, f"/card?after={number}")
