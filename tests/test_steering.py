"""What Claude Code decides about something said mid-task, and the queue that follows from it."""

import pytest

from freefall_win import claude_engine, steering
from freefall_win.steering import WAITING_MAX, Decision, Meanwhile, message, number_of, read_decisions


@pytest.mark.parametrize(
    ("written", "decisions", "rest"),
    [
        ("NOW 3", [Decision("now", 3)], ""),
        (
            "NEXT 4\nDROP 3\n\nGoing on with the roof.",
            [Decision("next", 4), Decision("drop", 3)],
            "Going on with the roof.",
        ),
        ("**NOW 12**\nSure.", [Decision("now", 12)], "Sure."),
        ("`NEXT #2`.", [Decision("next", 2)], ""),
        ("The house is done.", [], "The house is done."),
        ("What happens now 3 days before?", [], "What happens now 3 days before?"),
        ("I wrote NEXT 3 on the board.", [], "I wrote NEXT 3 on the board."),
        ("now 3 of them are open", [], "now 3 of them are open"),
        ("NOW 3 tabs are open.", [], "NOW 3 tabs are open."),
        ("Next 3", [Decision("next", 3)], ""),
        ("NEXT 3 - after this", [Decision("next", 3)], "after this"),
        ("- NOW 1, NEXT 2", [Decision("now", 1), Decision("next", 2)], ""),
        ("NOW 3. The roof is red now.\nAnything else?", [Decision("now", 3)], "The roof is red now.\nAnything else?"),
        ("DROP 1 (called off)", [Decision("drop", 1)], "(called off)"),
    ],
)
def test_only_a_line_of_its_own_is_a_decision(written, decisions, rest):
    assert read_decisions(written) == (decisions, rest)


def test_a_message_carries_its_number_and_other_text_has_none():
    assert number_of(message(7, "make it red")) == 7
    assert number_of("make it red") is None and number_of('type "[Said while you work, number 7]"') is None


def test_claude_is_told_the_rules():
    assert steering.RULES in claude_engine.SYSTEM_PROMPT and "{steering" not in claude_engine.SYSTEM_PROMPT


def test_requests_wait_in_the_order_they_were_said_whenever_they_were_decided():
    said = Meanwhile()
    for number, text in ((1, "open paint"), (2, "open notepad")):
        said.told(number, text)
    said.decide(Decision("next", 2))
    said.decide(Decision("next", 1))
    said.request_over()

    assert [said.take(), said.take(), said.take()] == ["open paint", "open notepad", ""]


def test_a_full_queue_says_so_and_keeps_what_is_in_it():
    said = Meanwhile()
    for number in range(WAITING_MAX):
        said.wait(number, f"job {number}")

    refused = said.wait(99, "one more")

    assert "not taken" in refused and said.waiting == [f"job {n}" for n in range(WAITING_MAX)]


def test_a_decision_about_a_number_nobody_used_changes_nothing():
    said = Meanwhile()
    said.wait(1, "open paint")

    shown = [said.decide(Decision(what, 42)) for what in ("now", "next", "drop")]

    assert shown == ["", "", ""] and said.waiting == ["open paint"]


def test_what_claude_read_but_did_not_mark_is_part_of_the_task():
    said = Meanwhile()
    said.told(1, "make it red")
    said.was_read(1)
    said.request_over()

    assert said.waiting == [] and not said.unread


def test_numbers_are_not_used_twice_even_after_a_stop():
    said = Meanwhile()
    first = said.new_number()
    said.clear()

    assert said.new_number() > first
