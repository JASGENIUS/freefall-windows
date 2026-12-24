"""The system Freefall runs on.

`desk` has the few calls the interface needs: win32.py on a PC and mac.py on a Mac, with the same functions in both.
`trust` says who can change a program: trust_win.py and trust_mac.py.
"""

from __future__ import annotations

from .words import IS_MAC

if IS_MAC:
    from . import mac as desk
    from . import trust_mac as trust
else:
    from . import trust_win as trust
    from . import win32 as desk

__all__ = ["desk", "trust"]
