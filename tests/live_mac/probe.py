"""Where do the keys go? Opens Freefall on a GitHub Mac and looks at each step of typing into its bar."""

from __future__ import annotations

import os
import sys
import time

import run as live

ESCAPE = 53
TRIES = (("open TextEdit", 0.01, 0), ("open Notes", 0.01, 0.5), ("open Calculator", 0.06, 0), ("undo", 0.01, 0))


def typed(text: str, gap: float) -> None:
    for letter in text:
        live.type_text(letter)
        time.sleep(gap)


def value_of(element: object, name: str) -> object:
    import ApplicationServices as Access

    error, value = Access.AXUIElementCopyAttributeValue(element, name, None)
    return f"error {error}" if error else value


def focus(pid: int) -> str:
    import ApplicationServices as Access
    from AppKit import NSWorkspace

    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    app = Access.AXUIElementCreateApplication(pid)
    window, field = value_of(app, "AXFocusedWindow"), value_of(app, "AXFocusedUIElement")
    said = [f"front: {front.localizedName() if front else None}", f"trusted: {Access.AXIsProcessTrusted()}"]
    said += [f"window: {window if isinstance(window, str) else value_of(window, 'AXTitle')}"]
    said += [f"field: {field if isinstance(field, str) else (value_of(field, 'AXRole'), value_of(field, 'AXValue'))}"]
    return ", ".join(said)


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true" or sys.platform != "darwin":
        return 2
    from freefall_win import mac_app

    print("macOS", live.run("sw_vers", "-productVersion"), "Python", sys.version.split()[0])
    live.prepare()
    live.allow(mac_app.IDENTIFIER)
    app = mac_app.install()
    pid = live.opened(app)
    live.logs()
    if not pid:
        print("==== the launcher by itself")
        print(live.run(str(app / "Contents/MacOS/Freefall"), limit=15)[-3000:])
        return 1
    live.let_it_see("first")
    live.shortcut(pid)
    print("bar open  |", focus(pid))
    live.tap(ESCAPE)
    time.sleep(1)
    for text, gap, pause in TRIES:
        live.shortcut(pid)
        typed(text, gap)
        time.sleep(pause)
        before = focus(pid)
        live.tap(live.RETURN)
        time.sleep(2)
        print(f"{text!r}, {gap} s apart, {pause} s before Return | {before} | after: {focus(pid)}", flush=True)
        live.tap(ESCAPE)
        time.sleep(2)
    live.logs()

    print("==== the same into TextEdit")
    live.run("/usr/bin/open", "-a", "TextEdit")
    time.sleep(3)
    live.tap(45, 0x10_0000)  # cmd+n
    time.sleep(1.5)
    live.tap(0)
    live.type_text("bcd")
    time.sleep(1)
    print("TextEdit  |", live.in_front(), "|", repr(live.typed_in("TextEdit")))
    live.look("textedit")
    return bool(live.problems)


if __name__ == "__main__":
    raise SystemExit(main())
