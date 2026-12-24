"""The way in for the phone. Tailscale itself is played by a stand-in: no test asks the real one anything."""

import subprocess
import sys
from pathlib import Path

import pytest

from freefall_win import tailnet
from freefall_win.tailnet import Me, Share, TailnetProblem
from freefall_win.words import COMPUTER, IS_MAC

STATUS = {
    "BackendState": "Running",
    "CertDomains": ["my-pc.example.ts.net"],
    "Self": {"DNSName": "My-PC.example.ts.net.", "UserID": 7},
    "User": {"7": {"LoginName": "Someone@example.com"}, "8": {"LoginName": "other@example.com"}},
}
MY_PC = Me("my-pc.example.ts.net", "someone@example.com")


@pytest.fixture
def answers(monkeypatch):
    given = {"status": STATUS, "serve": {}}
    monkeypatch.setattr(tailnet, "_ask", lambda *words: given[words[0]])
    monkeypatch.setattr(tailnet, "_is_free", lambda _port: True)
    return given


def test_this_pc_and_its_account_are_read_from_what_tailscale_says(answers):
    assert tailnet.me() == MY_PC


@pytest.mark.parametrize(
    "changed, says, page",
    [
        ({"BackendState": "Stopped"}, "off or signed out", ""),
        ({"BackendState": "NeedsLogin", "Self": None}, "off or signed out", ""),
        ({"CertDomains": None}, "no HTTPS", tailnet.DNS_PAGE),
        ({"Self": {"DNSName": "bad name/..", "UserID": 7}}, "no HTTPS", tailnet.DNS_PAGE),
        ({"Self": {"DNSName": "my-pc.example.ts.net.", "UserID": 9}}, "off or signed out", ""),
        ({"User": {"7": {"LoginName": ""}}}, "off or signed out", ""),
    ],
)
def test_what_is_missing_is_said_with_the_page_that_helps(answers, changed, says, page):
    answers["status"] = STATUS | changed

    with pytest.raises(TailnetProblem, match=says) as problem:
        tailnet.me()
    assert problem.value.page == page


def test_without_tailscale_the_user_hears_where_to_get_it():
    with pytest.raises(TailnetProblem, match=f"not on this {COMPUTER}") as problem:
        tailnet.me()
    assert problem.value.page == tailnet.DOWNLOAD


def test_the_phone_finds_its_page_at_the_same_place_again(answers):
    assert tailnet.pick_port(8733) == 8733
    assert tailnet.pick_port(0) == tailnet.PORTS[0] and tailnet.pick_port(443) == tailnet.PORTS[0]


def test_what_this_pc_serves_already_is_left_alone(answers, monkeypatch):
    answers["serve"] = {
        "TCP": {"443": {"HTTPS": True}, "8720": {"HTTPS": True}},
        "Foreground": {"abc": {"TCP": {"8721": {"HTTPS": True}}}},
    }
    monkeypatch.setattr(tailnet, "_is_free", lambda port: port != 8722)

    assert tailnet.pick_port(8721) == 8723


def test_no_free_place_is_a_problem_and_not_a_loop(answers, monkeypatch):
    monkeypatch.setattr(tailnet, "_is_free", lambda _port: False)

    with pytest.raises(TailnetProblem, match="taken"):
        tailnet.pick_port(8720)


# ------------------------------------------------------------------ opening it
@pytest.fixture
def tailscale(monkeypatch):
    """Runs this Python program in the place of `tailscale serve`."""
    started = []
    popen = subprocess.Popen

    def play(program: str) -> list:
        def start(argv, **options):
            if "tailscale.exe" not in argv:
                return popen(argv, **options)  # what ends a program, such as taskkill
            started.append((argv, options["env"], popen([sys.executable, "-u", "-c", program], **options)))
            return started[-1][2]

        monkeypatch.setattr(tailnet.subprocess, "Popen", start)
        return started

    monkeypatch.setattr(tailnet, "program", lambda: "tailscale.exe")
    return play


OPENS = "print('Available within your tailnet:\\n\\nhttps://my-pc.example.ts.net:8720/'); import time; time.sleep(60)"


def test_the_address_is_there_until_it_is_closed(tailscale, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "made-up")
    started = tailscale(OPENS)

    share = Share(MY_PC, 8720, 5555)
    was_open = share.open
    share.close()

    argv, environment, process = started[0]
    assert argv[-4:] == ["tailscale.exe", "serve", "--https=8720", "http://127.0.0.1:5555"]
    assert [Path(word).name for word in argv[:-4]][2:] == (["leash.py"] if IS_MAC else [])
    assert share.url == "https://my-pc.example.ts.net:8720" and "GEMINI_API_KEY" not in environment
    assert was_open and not share.open and process.poll() is not None


def test_without_a_leash_it_does_not_open_at_all(tailscale, monkeypatch):
    started = tailscale(OPENS)

    def refuse(_process):
        raise TailnetProblem("Windows would not tie Tailscale to Freefall (error 5).")

    monkeypatch.setattr(tailnet, "_leash", refuse)
    with pytest.raises(TailnetProblem, match="would not tie"):
        Share(MY_PC, 8720, 5555)
    assert started[0][2].poll() is not None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ends the process")
def test_tailscale_ends_with_freefall_even_after_a_crash():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    leash = tailnet._leash(child)
    was_running = child.poll() is None
    del leash  # what Windows does when Freefall is gone

    child.wait(10)
    assert was_running


@pytest.mark.parametrize(
    "program, says, page",
    [
        ("print('error: no')", "did not open the way for your phone. error: no", ""),
        (
            "print('To enable, visit:\\nhttps://login.tailscale.com/f/serve?node=n1'); import time; time.sleep(60)",
            "allow this once",
            "https://login.tailscale.com/f/serve?node=n1",
        ),
    ],
)
def test_when_tailscale_refuses_nothing_is_left_running(tailscale, program, says, page):
    started = tailscale(program)

    with pytest.raises(TailnetProblem, match=says) as problem:
        Share(MY_PC, 8720, 5555)
    assert problem.value.page == page and started[0][2].poll() is not None
