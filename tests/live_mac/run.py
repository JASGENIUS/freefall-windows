"""The whole of Freefall on a real Mac, with nobody there: opened as an app, asked for something, and looked at.

Only for GitHub's Macs, which are thrown away afterwards: it types, clicks and gives itself macOS' permissions. A
stand-in for Claude Code (`claude`, next to this) answers, so no account is needed and nothing is sent anywhere.
Run with the Python that Freefall was installed into.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import wave
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).parent
OUT = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "live"
SAID = Path("/tmp/freefall-live.txt")
TYPED = "Hello from Freefall on a Mac"
SPACE, RETURN, ESCAPE, CTRL = 49, 36, 53, 0x4_0000
SERVICES = ("kTCCServiceScreenCapture", "kTCCServiceAccessibility", "kTCCServiceMicrophone", "kTCCServiceListenEvent")
ASKS = ("UserNotificationCenter", "universalAccessAuthWarn", "CoreServicesUIAgent", "replayd", "SecurityAgent")
problems: list[str] = []


def run(*command: str, limit: float = 60) -> str:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=limit, check=False)
    except subprocess.TimeoutExpired:
        return f"no answer in {limit:.0f} s"
    return (done.stdout + done.stderr).strip()


def check(what: str, good: bool, detail: object = "") -> bool:
    print("ok  " if good else "FAIL", what, detail, flush=True)
    if not good:
        problems.append(what)
    return good


def wait_for(test: Callable[[], object], limit_s: float = 30.0) -> object:
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        if found := test():
            return found
        time.sleep(0.1)
    return None


def look(name: str) -> None:
    run("/usr/sbin/screencapture", "-x", str(OUT / f"{name}.png"))


# ------------------------------------------------------------------ before
def allow(identifier: str) -> None:
    """What the user does in macOS' settings. Possible because GitHub's Macs leave this file open."""
    row = f"'{identifier}',0,2,4,1,NULL,NULL,0,'UNUSED',NULL,0,{int(time.time())}"
    columns = "service,client,client_type,auth_value,auth_reason,auth_version,csreq,policy_id"
    columns += ",indirect_object_identifier_type,indirect_object_identifier,indirect_object_code_identity,flags"
    columns += ",last_modified"
    ours = Path.home() / "Library/Application Support/com.apple.TCC/TCC.db"
    for file in ("/Library/Application Support/com.apple.TCC/TCC.db", str(ours)):
        for service in SERVICES:
            said = run(
                "sudo", "sqlite3", file, f"INSERT OR REPLACE INTO access ({columns}) VALUES ('{service}',{row});"
            )
            if said:
                print("permission", service, said)


def prepare() -> None:
    from freefall_win import settings

    OUT.mkdir(parents=True, exist_ok=True)
    SAID.unlink(missing_ok=True)
    claude = Path.home() / ".local/bin/claude"
    claude.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(HERE / "claude", claude)
    claude.chmod(0o755)
    chosen = settings.Settings().with_(
        planner=settings.PLANNER_CLAUDE,
        accepted_planners=(settings.PLANNER_CLAUDE,),
        mode="drive",
        drive_consent=True,
        confirmations=False,
        auto_update=False,
        transcript=True,
    )
    settings.save(chosen)


# ------------------------------------------------------------------ the app
def pid_of(app: Path) -> int:
    found = run("/usr/bin/pgrep", "-f", f"^{app}/Contents/MacOS/")
    return int(found.split()[0]) if found else 0


def windows_of(pid: int) -> list[tuple[int, int]]:
    import Quartz

    shown = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
    ours = [w["kCGWindowBounds"] for w in shown or () if w["kCGWindowOwnerPID"] == pid]
    return [(int(b["Width"]), int(b["Height"])) for b in ours]


def seconds_used(pid: int) -> float:
    """Processor time so far."""
    minutes, _, seconds = run("/bin/ps", "-o", "cputime=", "-p", str(pid)).rpartition(":")
    return float(seconds or 0) + 60 * float(minutes.split(":")[-1] or 0)


def why_not(heard: list[Path], pid: int) -> None:
    """All there is to know about an app that did not come up."""
    look("not-up")
    print("still there:", run("/bin/ps", "-o", "pid,stat,etime,command", "-p", str(pid)))
    for path in heard:
        print(
            f"---- {path.name}\n{path.read_text(encoding='utf-8', errors='replace')[-6000:] if path.is_file() else '-'}"
        )
    crashes()
    about = 'process == "Freefall" OR (eventMessage CONTAINS "io.github.jasgenius.freefall" AND messageType >= 16)'
    said = run("/usr/bin/log", "show", "--last", "2m", "--style", "compact", "--predicate", about)
    print(f"---- what macOS noted\n{said[-7000:]}")


def crashes() -> None:
    """macOS' own reports: why it ended, and where the thread was that it ended for."""
    folder = Path.home() / "Library/Logs/DiagnosticReports"
    wait_for(lambda: list(folder.glob("Freefall*")), 15)
    for path in folder.glob("Freefall*"):
        print(f"---- {path.name}")
        try:
            report = json.loads(path.read_text(encoding="utf-8").partition("\n")[2])
            print(report.get("exception"), report.get("termination"), report.get("asi"))
            for thread in (each for each in report["threads"] if each.get("triggered")):
                print("thread", thread.get("name"), thread.get("queue"))
                print(*(f"  {frame.get('symbol', '?')}" for frame in thread["frames"][:25]), sep="\n")
        except (ValueError, KeyError, TypeError) as exc:
            print(f"{exc!r}: {path.read_text(encoding='utf-8', errors='replace')[:6000]}")


def logs() -> None:
    from freefall_win import settings

    for name in ("app.log", "transcript.log", "crash.log"):
        path = settings.log_dir() / name
        print(f"---- {name}\n{path.read_text(encoding='utf-8')[-5000:] if path.is_file() else 'not there'}")


def opened(app: Path) -> int:
    """Its number, or 0 when it is not up."""
    from freefall_win import settings, updates

    running = updates.folder() / "running.json"
    running.unlink(missing_ok=True)  # from the last time
    began = time.monotonic()
    heard = [OUT / "app-out.txt", OUT / "app-err.txt"]
    keep = ["--stdout", str(heard[0]), "--stderr", str(heard[1])]
    run("/usr/bin/open", "-n", *keep, "-a", str(app), "--args", "--ask", "a request from another program")
    pid = wait_for(lambda: pid_of(app)) or 0
    up = wait_for(lambda: running.is_file() or not pid_of(app), 60) and running.is_file()
    if not check("the app opens", bool(pid and up), f"{time.monotonic() - began:.1f} s"):
        why_not(heard, pid)
        return 0
    time.sleep(3)
    logged = settings.log_dir() / "transcript.log"
    said = logged.read_text(encoding="utf-8") if logged.is_file() else ""
    check("another program cannot give it a request", "another program" not in said)
    return pid


def stays_in_the_bar(pid: int) -> None:
    """Letters typed as soon as the bar is there. None may reach the window behind it, however often it is opened."""
    reached = []
    for pause in (0.5, 0.2, 0.1, 0.05, 0.0):
        wait_for(lambda: not windows_of(pid), 15)  # a card that goes away is not the bar coming
        before = windows_of(pid)
        tap(SPACE, CTRL)
        wait_for(lambda before=before: windows_of(pid) != before, 10)
        time.sleep(pause)
        type_text("abcdefghijklmnopqrstuvwxyz0123456789")
        time.sleep(0.4)
        there = typed_in("TextEdit")
        if there not in ("", "no field"):
            reached.append((pause, there))
        tap(ESCAPE)
        wait_for(lambda before=before: windows_of(pid) == before, 5)
        time.sleep(0.3)
    check("what is typed into the bar stays there", not reached, reached or f"5 times, {in_front()} is back in front")


def a_tap_is_a_tap(pid: int) -> None:
    """Freefall stands still for a moment while the shortcut is tapped, as on a Mac with a lot to do. The key was up
    again long before it could be meant for talking."""
    from freefall_win import settings

    log = settings.log_dir() / "app.log"
    taken = []
    for _ in range(5):
        tap(ESCAPE)
        wait_for(lambda: not windows_of(pid), 15)
        size = log.stat().st_size
        press(SPACE, CTRL, down=True)
        time.sleep(0.05)
        os.kill(pid, signal.SIGSTOP)
        press(SPACE, CTRL, down=False)
        time.sleep(0.6)
        os.kill(pid, signal.SIGCONT)
        wait_for(lambda size=size: "shortcut:" in log.read_text(encoding="utf-8")[size:], 3)
        time.sleep(0.3)
        new = log.read_text(encoding="utf-8")[size:].splitlines()
        taken.append([line.partition("shortcut: ")[2] for line in new if "shortcut:" in line])
    tap(ESCAPE)
    wait_for(lambda: not windows_of(pid), 15)
    check("a tap is not taken for talking", all(each == ["tap, opens the bar"] for each in taken), taken)


def ask(pid: int) -> None:
    """Something a model has to plan. The stand-in answers with the lines in the request."""
    shortcut(pid)
    lines = ["press cmd+n", "wait 1500", f'type "{TYPED}"', "wait 500"]
    began = time.monotonic()
    type_text("lines: " + "; ".join(lines))
    time.sleep(0.5)
    behind = typed_in("TextEdit")
    check(
        "what is typed into the bar does not reach the window behind it",
        "lines" not in behind,
        f"{behind!r}, {in_front()}",
    )
    tap(RETURN)
    acted = wait_for(lambda: SAID.is_file() and "freefall_act" in SAID.read_text(), 90)
    check("a request gets through to the mouse and keyboard", bool(acted), f"{time.monotonic() - began:.1f} s")
    print(SAID.read_text() if SAID.is_file() else "nothing was asked")
    look("typed")
    check("it typed into TextEdit", TYPED in (text := typed_in("TextEdit")), repr(text))
    time.sleep(3)


def ask_something_simple(pid: int) -> None:
    """No model is needed for this one."""
    shortcut(pid)
    type_text("open TextEdit")
    began = time.monotonic()
    tap(RETURN)
    there = wait_for(lambda: in_front() == "TextEdit", 20)
    took = time.monotonic() - began
    check("a simple request is done without a model", bool(there) and not SAID.is_file(), f"{took:.2f} s, {in_front()}")
    time.sleep(3)
    look("opened")


def in_front() -> str:
    asn = run("/usr/bin/lsappinfo", "front")
    return run("/usr/bin/lsappinfo", "info", "-only", "name", asn).rpartition("=")[2].strip('"')


def typed_in(app: str) -> str:
    """The text in that app's window, as macOS tells programs that may use the keyboard."""
    import ApplicationServices as Access

    found = run("/usr/bin/pgrep", "-x", app)
    if not found:
        return "it does not run"
    _error, field = Access.AXUIElementCopyAttributeValue(
        Access.AXUIElementCreateApplication(int(found.split()[0])), "AXFocusedUIElement", None
    )
    return str(Access.AXUIElementCopyAttributeValue(field, "AXValue", None)[1]) if field is not None else "no field"


def let_it_see(name: str) -> None:
    """macOS asks once more, and then about once a month, whether the app may go on seeing the screen."""
    import Quartz

    def question() -> dict | None:
        shown = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID)
        for each in shown or ():
            box = each["kCGWindowBounds"]
            if each["kCGWindowOwnerName"] in ASKS and box["Width"] < 400 and box["Height"] > 200:
                return box
        return None

    box = wait_for(question, 10)
    look(name)
    print("macOS asks whether the app may see the screen:", dict(box) if box else "no")
    if box:
        click(box["X"] + box["Width"] / 2, box["Y"] + 0.805 * box["Height"])
        check("Allow is all macOS wants", bool(wait_for(lambda: question() is None, 5)))


def click(x: float, y: float) -> None:
    import Quartz

    for kind in (Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, (x, y), 0))
        time.sleep(0.1)


def press(key: int, flags: int, *, down: bool) -> None:
    import Quartz

    event = Quartz.CGEventCreateKeyboardEvent(None, key, down)
    Quartz.CGEventSetFlags(event, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def tap(key: int, flags: int = 0) -> None:
    for down in (True, False):
        press(key, flags, down=down)
        time.sleep(0.05)


def type_text(text: str) -> None:
    import Quartz

    for letter in text:
        for down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
            Quartz.CGEventKeyboardSetUnicodeString(event, 1, letter)
            Quartz.CGEventSetFlags(event, 0)  # or macOS 26 takes Ctrl, from the shortcut before, as still held
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.01)


def shortcut(pid: int) -> None:
    before = windows_of(pid)
    tap(SPACE, CTRL)
    opened = wait_for(lambda: windows_of(pid) != before, 10)
    time.sleep(0.5)
    check("Ctrl+Space opens it from another program", bool(opened), windows_of(pid))
    look("prompt")


def at_rest(pid: int) -> None:
    time.sleep(5)
    before, began = seconds_used(pid), time.monotonic()
    time.sleep(20)
    share = 100 * (seconds_used(pid) - before) / (time.monotonic() - began)
    check("it leaves the processor alone when nothing runs", share < 3, f"{share:.1f} % of one core")
    print(run("/bin/ps", "-axo", "pid,ppid,rss,%cpu,command", "-r")[:1800])
    print(run("/usr/bin/top", "-l", "2", "-s", "10", "-stats", "pid,command,cpu,idlew,power", "-pid", str(pid))[-160:])
    print(run("/usr/bin/sample", str(pid), "3", "1", "-mayDie")[:6000])


def leaves(app: Path, pid: int) -> None:
    os.kill(pid, 9)  # as in a crash: nothing may stay behind
    gone = wait_for(lambda: not run("/usr/bin/pgrep", "-f", "freefall_win.brain|freefall.cli"), 20)
    check("nothing stays behind after a crash", bool(gone), run("/usr/bin/pgrep", "-fl", "freefall"))


# ------------------------------------------------------------------ the parts, with their times
def pictures() -> None:
    from freefall.capture.displays import list_displays

    from freefall_win.desktop_picture import make_backend

    backend, display = make_backend(), list_displays()[0]
    times = []
    for _ in range(10):
        began = time.perf_counter()
        picture = backend.grab(display, 1280)
        times.append(1000 * (time.perf_counter() - began))
    picture.save(OUT / "own-picture.png")
    check("a picture of the screen", max(picture.size) <= 1280, f"{picture.size}, ms: {[round(t) for t in times]}")


def speech(models: list[str]) -> None:
    from freefall_win import first_run, voice

    for model in models:
        first_run.install_speech(model, lambda _line: None)
    said = {"Freefall, open Notes": "notes", "Freefall, open Safari and go to YouTube": "youtube", "Stop": "stop"}
    print("speech threads:", voice.desk.speech_threads(), "of", os.cpu_count())
    for model in models:
        voice.transcribe(model, bytes(2 * voice.RATE_HZ))  # loads it
        right = count = 0
        began = time.perf_counter()
        for speaker in ("Samantha", "Daniel", "Karen", "Rishi", "Fred"):
            for number, (text, word) in enumerate(said.items()):
                path = OUT / f"{speaker}-{number}.wav"
                run("/usr/bin/say", "-v", speaker, "-o", str(path), "--data-format=LEI16@16000", text)
                with wave.open(str(path)) as sound:
                    pcm = sound.readframes(sound.getnframes())
                each = time.perf_counter()
                heard = voice.transcribe(model, pcm)
                print(f"{model} {time.perf_counter() - each:.2f} s {speaker}: {text!r} -> {heard!r}")
                count, right = count + 1, right + (word in heard.lower())
                path.unlink()
        check(f"speech with {model}", right > count * 0.6, f"{right} of {count}, {time.perf_counter() - began:.1f} s")


def keys() -> None:
    from freefall_win import credentials

    target = "Freefall for Mac: live test"
    credentials.save(target, "test", "made-up", "Made by a test")
    kept = credentials.read(target)
    credentials.remove(target)
    check("the keychain keeps a key and gives it up", kept == "made-up" and not credentials.read(target))


def looks() -> None:
    """Pictures of the windows, light and dark, with the letters a Mac has."""
    said = run(sys.executable, str(HERE / "looks.py"), str(OUT))
    check("the windows can be drawn", len(list(OUT.glob("window-*.png"))) > 5, said[-1500:])


HEARD = """
import time
from freefall_win import voice
recorder, began = voice.Recorder(), time.monotonic()
recorder.start()
while not (recorder.hears or recorder.problem) and time.monotonic() - began < 10:
    time.sleep(0.01)
print("first sound after", round(recorder.first_sound_s, 2), "s", recorder.problem)
began = time.monotonic()
recorder.stop()
print("let go in", round(time.monotonic() - began, 2), "s")
"""


def microphone() -> None:
    """A real one, or a Mac without: either way nothing may hang. The app itself opens it in the background."""
    said = run(sys.executable, "-c", HEARD, limit=30)
    check("the microphone is opened and let go", "let go in" in said, said[-400:])
    again = run(sys.executable, str(HERE / "microphone.py"), "freefall", "60", limit=120)
    check("the microphone opens and closes 60 times", "60 times" in again, again[-600:])
    print("through PortAudio:", run(sys.executable, str(HERE / "microphone.py"), "portaudio", "60", limit=120)[-300:])


def in_a_notch() -> None:
    said = run(sys.executable, "-u", str(HERE / "notch.py"), str(OUT))
    check("the windows hang from a notch", said.endswith("problems: none"), f"\n{said[-5000:]}")


def memory_of(pid: int) -> int:
    """In MB, as the Activity Monitor counts it."""
    said = run("/usr/bin/footprint", "-p", str(pid))
    found = re.search(r"Footprint: ([\d.]+) (KB|MB|GB)", said)
    return round(float(found[1]) * {"KB": 0.001, "MB": 1, "GB": 1000}[found[2]]) if found else -1


def speech_at_rest(model: str) -> None:
    """The speech model gives its memory back, and is there again for the next words."""
    from freefall_win import voice

    before = memory_of(os.getpid())
    voice.rest()
    wait_for(lambda: not any(t.name == "freefall-speech-rest" for t in threading.enumerate()), 20)
    after = memory_of(os.getpid())
    began = time.perf_counter()
    voice.transcribe(model, bytes(2 * voice.RATE_HZ))
    check(
        f"{model} rests", 0 < after < before / 2, f"{before} -> {after} MB, back in {time.perf_counter() - began:.1f} s"
    )


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true" or sys.platform != "darwin":
        print("This is only for GitHub's Macs: it types and clicks.")
        return 2
    from freefall_win import mac_app

    print(
        "macOS",
        run("sw_vers", "-productVersion"),
        run("sysctl", "-n", "machdep.cpu.brand_string"),
        run("csrutil", "status"),
    )
    prepare()
    allow(mac_app.IDENTIFIER)
    for step in (keys, pictures, looks, in_a_notch, microphone):
        try:
            step()
        except Exception as exc:  # noqa: BLE001 - the rest is worth knowing too
            check(step.__name__, False, repr(exc))
    app = mac_app.install()
    check("macOS finds the app signed", not run("/usr/bin/codesign", "--verify", "--strict", str(app)))
    if pid := opened(app):
        try:
            let_it_see("first")
            ask_something_simple(pid)
            stays_in_the_bar(pid)
            a_tap_is_a_tap(pid)
            ask(pid)
            at_rest(pid)
            leaves(app, pid)
        except Exception as exc:  # noqa: BLE001 - what it logged says why
            check("the app stays up", False, repr(exc))
        if not SAID.is_file() or "Error executing" in SAID.read_text():
            crashes()
    logs()
    if models := sys.argv[1:]:
        speech(models)
        speech_at_rest(models[0])
    print("problems:", problems or "none")
    return bool(problems)


if __name__ == "__main__":
    raise SystemExit(main())
