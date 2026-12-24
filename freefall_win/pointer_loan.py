"""Freefall borrows the mouse pointer for a click and puts it back.

Windows has one mouse pointer, and a click lands under it. So for the length
of a click the pointer goes to the target, and then it returns to where the
user left it. The pointer the user watches move is Freefall's own drawn one.

A line that hovers (`move`) or holds a button down needs the pointer to stay,
so it stays until a later line or the end of the request gives it back. If the
user moves the mouse in the meantime, it is theirs again and stays where they
put it.
"""

from __future__ import annotations

from collections.abc import Callable

from .system import desk

Point = tuple[int, int]

SETTLE_S = 0.03  # the clicked window gets this long to take the click before the pointer leaves
SETTLE_SLOW_S = 0.12  # a drop or a right-click menu is placed by where the pointer is a moment later
MOVED_PX = 3  # further than this from where Freefall left it: the user moved it
BORROWING_VERBS = frozenset({"move", "click", "double", "drag", "scroll"})


def _apart(a: Point, b: Point) -> bool:
    return abs(a[0] - b[0]) > MOVED_PX or abs(a[1] - b[1]) > MOVED_PX


class PointerLoan:
    def __init__(
        self,
        where: Callable[[], Point | None] = desk.cursor_pos,
        put: Callable[[int, int], None] = desk.set_cursor_pos,
    ) -> None:
        self._where, self._put = where, put
        self._home: Point | None = None  # where the user had the pointer when Freefall took it
        self._left_at: Point | None = None  # where Freefall left it, when a line needed it to stay

    @property
    def out(self) -> bool:
        """Whether the pointer is away from where the user had it."""
        return self._home is not None

    def take(self) -> None:
        """Before a line that moves the pointer: remember where the user has it."""
        now = self._where()
        if now is None:
            return
        if self._home is None or self._left_at is None or _apart(now, self._left_at):
            self._home = now  # not borrowed yet, or the user has moved it since
        self._left_at = None

    def leave(self, *, moved: bool = True) -> None:
        """The line that just ran needs the pointer to stay where it is. `moved`: that line moved it.

        A line that did not move it must not take a fresh reading: the user may
        have moved the mouse since the hover, and that has to stay noticed."""
        if moved or self._left_at is None:
            self._left_at = self._where()

    def give_back(self) -> None:
        """Put the pointer back where the user had it, unless they have moved it themselves."""
        home, left_at = self._home, self._left_at
        self._home = self._left_at = None
        if home is None:
            return
        now = self._where()
        if left_at is not None and now is not None and _apart(now, left_at):
            return
        self._put(*home)
