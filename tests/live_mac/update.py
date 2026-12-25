"""A real update on a real Mac: from this version to a newer one, then to one that does not start. Only for GitHub's Macs.

Freefall was installed from GitHub, as people do, and its app has its permissions. The newer versions are copies of the
code here with another number. Run after run.py, with the Python that Freefall was installed into.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import shutil
import signal
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import run as live

if TYPE_CHECKING:
    from freefall_win.updates import Install

NEXT, BROKEN = "0.99.0", "0.99.1"
CODE = Path(__file__).resolve().parents[2]


def made(version: str, *, starts: bool = True) -> Path:
    """The code of a newer version."""
    folder = live.OUT.parent / f"freefall-{version}"
    shutil.copytree(CODE, folder, ignore=shutil.ignore_patterns(".git", ".venv", "tests"))
    package = folder / "freefall_win"
    first = package / "__init__.py"
    text = first.read_text(encoding="utf-8")
    first.write_text(re.sub(r'__version__ = "[^"]+"', f'__version__ = "{version}"', text), encoding="utf-8")
    if not starts:
        main = package / "main.py"
        text = main.read_text(encoding="utf-8")
        main.write_text(
            text.replace("def main() -> int:\n", "def main() -> int:\n    raise SystemExit(3)\n"), encoding="utf-8"
        )
    return folder


def running() -> str:
    from freefall_win import updates

    try:
        return str(json.loads((updates.folder() / "running.json").read_text(encoding="utf-8")).get("version"))
    except (OSError, ValueError):
        return ""


def change_over(app: Path, install: Install, version: str, code: Path) -> None:
    """What the app does by itself once a release is out, with the code from here in the place of the release."""
    from freefall_win import updates

    updates.source_of = lambda _version: f"freefall-win @ {code.as_uri()}"
    began = time.monotonic()
    updates.fetch(version, threading.Event())
    print(f"fetched and tried {version}: {time.monotonic() - began:.1f} s", flush=True)
    pid, make_job = live.pid_of(app), updates.make_job
    if not pid:
        raise RuntimeError("no Freefall runs that could be changed over")
    updates.make_job = lambda *what: dataclasses.replace(make_job(*what), pid=pid)
    helper = updates.hand_over(version, install)
    updates.make_job = make_job
    began = time.monotonic()
    updates.go(helper)
    os.kill(pid, signal.SIGTERM)
    helper.wait(300)
    print(f"changed over to {version}, code {helper.returncode}: {time.monotonic() - began:.1f} s", flush=True)


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true" or sys.platform != "darwin":
        print("This is only for GitHub's Macs.")
        return 2
    from freefall_win import __version__, mac_app, updates

    app = mac_app.place()
    install = updates.find_install()  # asked once: the newer versions come from a folder, not from GitHub
    live.check("it came from GitHub", install.kind == updates.INSTALLED, install)
    signed = live.run("/usr/bin/codesign", "-dvvv", str(app))
    if not live.opened(app):
        live.logs()
        return 1
    live.check("the old version runs", running() == __version__, running())

    change_over(app, install, NEXT, made(NEXT))
    pid = live.wait_for(lambda: live.pid_of(app)) or 0
    live.check("the new version runs", running() == NEXT and bool(pid), running())
    live.check("macOS sees the same app", live.run("/usr/bin/codesign", "-dvvv", str(app)) == signed)
    live.let_it_see("after-update")
    live.run("/usr/bin/pkill", "-x", "TextEdit")
    live.SAID.unlink(missing_ok=True)
    live.ask_something_simple(pid)  # needs the permissions that the user gave the old version

    change_over(app, install, BROKEN, made(BROKEN, starts=False))
    pid = live.wait_for(lambda: live.pid_of(app)) or 0
    live.check("a version that does not start is taken back", bool(live.wait_for(lambda: running() == NEXT)), running())
    left = [p.name for p in install.folder.parent.glob(".freefall*")]
    live.check("nothing is left of it", bool(pid) and not left, left)
    print(updates.log_path().read_text(encoding="utf-8")[-6000:])
    print("problems:", live.problems or "none")
    return bool(live.problems)


if __name__ == "__main__":
    raise SystemExit(main())
