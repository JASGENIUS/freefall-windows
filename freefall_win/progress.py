"""What a running task is doing right now, in plain words.

A step is reported once it is through, but the planner says beforehand which lines its call has. So while one
step runs, the card can name that one and not the one before it."""

from __future__ import annotations

from collections.abc import Sequence

LOOK = "look"  # not a line of the planner's: it looks at the screen
LONG_WAIT_MS = 1000
MAX_KEYS_CHARS = 24
MAX_NAME_CHARS = 30
WORDS = {
    LOOK: "Looking at the screen",
    "click": "Clicking",
    "double": "Double-clicking",
    "drag": "Dragging",
    "scroll": "Scrolling",
    "type": "Typing",
    "move": "Pointing",
    "copy": "Copying a picture",
}


def step_words(line: str) -> str:
    """What this line does, or "" when that is not worth a word. Never the text being typed."""
    verb, _, rest = line.strip().partition(" ")
    first = rest.split()[0] if rest.split() else ""
    if verb in ("press", "hold") and first:
        keys = "+".join(key.capitalize() for key in first.split("+"))[:MAX_KEYS_CHARS]
        return f"{'Pressing' if verb == 'press' else 'Holding'} {keys}"
    if verb == "open":
        name = rest.strip().strip('"')
        return "Opening a page" if ":" in name or len(name) > MAX_NAME_CHARS else f"Opening {name}"
    if verb == "wait":
        return "Waiting for the screen" if first.isdecimal() and int(first) >= LONG_WAIT_MS else ""
    return WORDS.get(verb, "")


class Progress:
    """Follows the lines of the planner's newest call."""

    def __init__(self) -> None:
        self.now = ""  # the line that runs now, LOOK, or "" when it is not known
        self.steps = 0  # that ran, without the waits
        self._left: tuple[str, ...] = ()
        self._looks_next = False

    def announce(self, lines: Sequence[str]) -> None:
        self._left, self._looks_next = tuple(lines), False
        self.now = self._left[0] if self._left else ""

    def look(self) -> None:
        """It asks for a picture, often in one breath with the lines before it."""
        if self._left:
            self._looks_next = True
        else:
            self.now = LOOK

    def ran(self, line: str, *, ok: bool) -> None:
        if ok and not line.startswith("wait"):
            self.steps += 1
        if line not in self._left:  # nobody said what is in the call
            self.now = line
            return
        self._left = self._left[self._left.index(line) + 1 :]
        if self._left:
            self.now = self._left[0]
        elif self._looks_next:
            self.now, self._looks_next = LOOK, False
        else:
            self.now = line
