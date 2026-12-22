"""What the user says while a task runs: a change to that task, or a request for afterwards.

Claude Code takes messages in while it works, and it knows what it is working
on, so it decides. It says what it decided in lines of its own ("NOW 3",
"NEXT 3", "DROP 3"), and Freefall keeps the queue: what waits runs in order,
each with an answer of its own, and "stop" empties it.

The ChatGPT planner takes nothing in while it works. There everything waits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

NOW, NEXT, DROP = "now", "next", "drop"
WAITING_MAX = 5  # a video playing in the room must not fill the evening with requests

RULES = """When the user says something while you work:
- A message that starts with "[Said while you work, number N]" came in the middle of a task. You decide what it is. Start your next reply with your decision, on a line of its own, before any tool call:
NOW N   it is about the task you are doing: a change, a correction, something to add, a question about it, or something the user wants done before you go on. Follow it straight away, and undo what no longer fits.
NEXT N  it is a different job that can wait. Do not start it and do not mention it in your answer. Finish the task you are on; request N comes to you again by itself when it is its turn.
DROP N  there is nothing to do for it: clearly not said to you (talk with somebody else, a video playing).
- Words like "no", "actually", "instead", "also", "make it", "not that one" are nearly always NOW. Another app or another goal that this task does not need is NEXT, even when it is short. When you cannot tell NOW from NEXT, it is NEXT.
- Requests you marked NEXT are waiting. When the user calls one off or replaces it, or you do it now after all, write DROP with its number as well, on a line of its own. A message that only calls one off is itself NOW.
- Several messages: one line for each. If the task was already finished when the message came in, it is NOW: just do it.
- Write these lines only for such messages, never otherwise."""

_START = r"[\s*`>-]*"
# In capitals at the start of a line: alone, with more behind a comma, a dash or the like, or with another behind it.
_DECISION = re.compile(
    rf"{_START}(NOW|NEXT|DROP)[ \t]+#?(\d{{1,6}})\b[*`]*[ \t]*(?:$|[-\u2013\u2014:;,.]+[ \t]*|(?=\()|(?=(?:NOW|NEXT|DROP)[ \t]+#?\d))"
)
_ON_ITS_OWN = re.compile(rf"{_START}(NOW|NEXT|DROP)[ \t]+#?(\d{{1,6}})\W*", re.IGNORECASE)
_SAID = re.compile(r"\[Said while you work, number (\d{1,6})\]")


@dataclass(frozen=True)
class Decision:
    what: str  # NOW, NEXT or DROP
    number: int


def message(number: int, text: str) -> str:
    return f"[Said while you work, number {number}] {text}"


def number_of(text: str) -> int | None:
    """The number of a message made by `message`, or None for anything else."""
    found = _SAID.match(text)
    return int(found.group(1)) if found else None


def read_decisions(text: str) -> tuple[list[Decision], str]:
    """The decisions in something Claude wrote, and the rest of the text."""
    decisions, rest = [], []
    for line in text.splitlines():
        while found := _ON_ITS_OWN.fullmatch(line) or _DECISION.match(line):
            decisions.append(Decision(found.group(1).lower(), int(found.group(2))))
            line = line[found.end() :]
        rest.append(line)
    return decisions, "\n".join(rest).strip() if decisions else text


class Meanwhile:
    """What was said while a request runs, and what waits to go next. Used from the interface thread only."""

    def __init__(self) -> None:
        self._count = 0  # numbers are never used twice: Claude Code remembers earlier ones
        self._told: dict[int, str] = {}  # passed on to the planner during this request
        self._unread: set[int] = set()  # those it has not taken in yet
        self._waiting: dict[int, str] = {}  # in the order they were asked for

    @property
    def waiting(self) -> list[str]:
        return list(self._waiting.values())

    @property
    def unread(self) -> bool:
        return bool(self._unread)

    def new_number(self) -> int:
        self._count += 1
        return self._count

    def told(self, number: int, text: str) -> None:
        self._told[number] = text
        self._unread.add(number)

    def was_read(self, number: int) -> None:
        self._unread.discard(number)

    def wait(self, number: int, text: str) -> str:
        """Put a request in the queue. Returns what the card says about it."""
        if number not in self._waiting and len(self._waiting) >= WAITING_MAX:
            return f"not taken, {WAITING_MAX} requests are waiting: {text}"
        self._waiting[number] = text
        count = len(self._waiting)
        return f"next: {text}" if count == 1 else f"{count} waiting, last: {text}"

    def decide(self, decision: Decision) -> str:
        """Do what the planner decided. Returns what the card says about it; empty when it means nothing."""
        number = decision.number
        said = self._told.pop(number, None)
        self._unread.discard(number)
        if decision.what == DROP:
            called_off = self._waiting.pop(number, None)
            if called_off is not None:
                return f"called off: {called_off}"
            return f"left out: {said}" if said is not None else ""
        if said is None:
            return ""
        return self.wait(number, said) if decision.what == NEXT else f"changing: {said}"

    def request_over(self) -> None:
        """What the planner never took in was not lost: it waits like the rest."""
        for number in sorted(self._unread):
            self.wait(number, self._told[number])
        self._waiting = dict(sorted(self._waiting.items()))
        self._told.clear()
        self._unread.clear()

    def take(self) -> str:
        """The request whose turn it is; empty when none waits."""
        first = next(iter(self._waiting), None)
        return "" if first is None else self._waiting.pop(first)

    def clear(self) -> None:
        self._told.clear()
        self._unread.clear()
        self._waiting.clear()
