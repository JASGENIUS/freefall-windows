"""Temporary: the same request to a freshly opened Freefall, over and over, until it is known why it once went away."""

from __future__ import annotations

import os
import sys
import time

import run as live


def once(app, number: int) -> str:
    live.run("/usr/bin/pkill", "-9", "-x", "TextEdit")
    live.SAID.unlink(missing_ok=True)
    pid = live.opened(app)
    if not pid:
        return "did not open"
    if number == 0:
        live.let_it_see("first")
    live.shortcut(pid)
    live.type_text("open TextEdit")
    live.tap(live.RETURN)
    live.wait_for(lambda: live.in_front() == "TextEdit", 20)
    time.sleep(1 + number % 3)
    live.shortcut(pid)
    before = live.typed_in("TextEdit")
    live.type_text(f'lines: press cmd+n; wait 1500; type "{live.TYPED}"; wait 500')
    live.tap(live.RETURN)
    said = live.wait_for(lambda: live.SAID.is_file() and "freefall_act" in live.SAID.read_text(), 60)
    time.sleep(0.5)
    after, there = live.typed_in("TextEdit"), live.pid_of(app) == pid
    good = there and after == live.TYPED
    if not good:
        live.look(f"round-{number}")
        print(live.SAID.read_text() if said else "nothing was asked")
        live.crashes()
        live.logs()
    if there:
        os.kill(pid, 9)
        time.sleep(1)
    return f"{'good' if good else 'BAD'}, still there: {there}, TextEdit before {before!r}, after {after!r}"


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true" or sys.platform != "darwin":
        return 2
    from freefall_win import mac_app

    live.prepare()
    live.allow(mac_app.IDENTIFIER)
    app, results = mac_app.install(), []
    end = time.monotonic() + 60 * float(sys.argv[1])
    while time.monotonic() < end:
        results.append(once(app, len(results)))
        print(f"==== round {len(results)}: {results[-1]}", flush=True)
    print("ALL:", sum(each.startswith("good") for each in results), "of", len(results), "good")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
