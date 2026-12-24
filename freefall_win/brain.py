"""Upstream's brain, with the Windows checks for the Codex CLI and NVIDIA's models added.

Run as `python -m freefall_win.brain serve ...`."""

from __future__ import annotations

import sys


def main() -> int:
    from freefall import cli
    from freefall.providers import chatgpt

    from . import api_brain, at_once, codex_win

    if sys.platform == "win32":
        codex_win.apply(chatgpt)
    api_brain.register()
    at_once.register()
    return cli.main() or 0


if __name__ == "__main__":
    raise SystemExit(main())
