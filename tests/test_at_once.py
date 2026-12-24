"""Requests that need no model. Nothing is opened, typed or scrolled."""

import pytest
from freefall import instant
from test_controller import ACCEPTED, FakeClaude, card, make, say, world  # noqa: F401 - pytest finds `world` by name

from freefall_win import at_once, events, settings
from freefall_win.mac_open import APP, Target

MORE = {"last_scroll": None, "now": 0.0, "app": None}
NOTES = Target(APP, "/Applications/Notes.app")
CLAUDE = ACCEPTED.with_(planner="claude", accepted_planners=("codex", "claude"))


def on(monkeypatch, is_mac, here=None):
    monkeypatch.setattr(at_once, "IS_MAC", is_mac)
    monkeypatch.setattr(at_once.mac_open, "find", lambda _name: here)


@pytest.mark.parametrize(("is_mac", "here", "opens"), [(True, NOTES, True), (True, None, False), (False, NOTES, False)])
def test_only_what_is_on_this_mac_is_opened_without_a_model(monkeypatch, is_mac, here, opens):
    monkeypatch.setattr(instant, "match", instant.match)
    on(monkeypatch, is_mac, here)

    at_once.register()

    system = "macos" if is_mac else "windows"
    assert bool(instant.match("open Notes", platform=system, **MORE)) == opens
    assert instant.match("scroll down", platform=system, **MORE).kind == "scroll"


@pytest.mark.parametrize(
    ("said", "display", "simple"),
    [
        ("Open Notes.", 0, True),
        ("press enter", settings.DISPLAY_ALL, True),
        ("scroll down", 1, True),
        ("scroll down", settings.DISPLAY_ALL, False),  # the middle of the picture may be on no display
        ("type hello", 0, False),  # Claude Code sees where that belongs
        ("open Notes and write a poem", 0, False),
        ("press the blue button", 0, False),
    ],
)
def test_what_claude_code_is_not_needed_for(monkeypatch, said, display, simple):
    on(monkeypatch, True, NOTES)

    assert at_once.needs_no_model(said, one_display=display != settings.DISPLAY_ALL) == simple


def test_the_card_says_what_was_done():
    assert at_once.answer('instant: open "Notes" (ok)') == "Opened Notes."
    assert at_once.answer("instant: press return (ok)") == "Done."
    assert at_once.answer("Two windows were open.") == "Two windows were open."


def test_a_simple_request_goes_past_claude_code_and_ends_when_the_brain_rests(world, monkeypatch):  # noqa: F811
    on(monkeypatch, True, NOTES)
    ctl = make(world, monkeypatch, CLAUDE)

    ctl.submit("open Notes")
    say(ctl, events.LABEL, "Listening")  # from before
    waiting = ctl._busy
    say(ctl, events.TASK, "open Notes", state="active")
    say(ctl, events.LABEL, "Working")
    say(ctl, events.TASK, "open Notes", state="done", notes=['instant: open "Notes" (ok)'])
    say(ctl, events.LABEL, "Listening")

    assert waiting and not ctl._busy and ctl._runner.calls == [("submit", "open Notes")] and FakeClaude.made == []
    assert card(ctl) == ("Done", "Opened Notes.")

    ctl.submit("what is on my screen?")
    assert len(FakeClaude.made) == 1
