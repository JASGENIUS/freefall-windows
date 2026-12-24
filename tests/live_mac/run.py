"""The whole of Freefall on a real Mac, with nobody there: opened as an app, asked for something, and looked at.

Only for GitHub's Macs, which are thrown away afterwards: it types, clicks and gives itself macOS' permissions. A
stand-in for Claude Code (`claude`, next to this) answers, so no account is needed and nothing is sent anywhere.
Run with the Python that Freefall was installed into.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import wave
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).parent
OUT = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "live"
SAID = Path("/tmp/freefall-live.txt")
TYPED = "Hello from Freefall on a Mac"
SERVICES = ("kTCCServiceScreenCapture", "kTCCServiceAccessibility", "kTCCServiceMicrophone", "kTCCServiceListenEvent")
problems: list[str] = []


def run(*command: str, limit: float = 60) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=limit, check=False)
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


def ask(app: Path) -> int:
    lines = ["press cmd+space", "wait 1000", 'type "TextEdit"', "wait 1500", "press return", "wait 4000"]
    lines += ["press cmd+n", "wait 1500", f'type "{TYPED}"', "wait 500"]
    began = time.monotonic()
    run("/usr/bin/open", "-n", "-a", str(app), "--args", "--ask", "lines: " + "; ".join(lines))
    pid = wait_for(lambda: pid_of(app)) or 0
    check("the app opens", bool(pid))
    acted = wait_for(lambda: SAID.is_file() and "freefall_act" in SAID.read_text(), 90)
    check("a request gets through to the mouse and keyboard", bool(acted), f"{time.monotonic() - began:.1f} s")
    print(SAID.read_text() if SAID.is_file() else "nothing was asked")
    look("typed")
    script = 'tell application "TextEdit" to get text of front document'
    check("it typed into TextEdit", TYPED in (text := run("/usr/bin/osascript", "-e", script)), repr(text))
    return pid


def press_shortcut(down: bool) -> None:
    import Quartz

    event = Quartz.CGEventCreateKeyboardEvent(None, 49, down)
    Quartz.CGEventSetFlags(event, Quartz.kCGEventFlagMaskControl)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def shortcut(pid: int) -> None:
    before = windows_of(pid)
    press_shortcut(True)
    time.sleep(0.05)
    press_shortcut(False)
    opened = wait_for(lambda: len(windows_of(pid)) > len(before), 10)
    check("Ctrl+Space opens it from another program", bool(opened), windows_of(pid))
    look("prompt")


def at_rest(pid: int) -> None:
    time.sleep(5)
    before, began = seconds_used(pid), time.monotonic()
    time.sleep(20)
    share = 100 * (seconds_used(pid) - before) / (time.monotonic() - began)
    check("it leaves the processor alone when nothing runs", share < 3, f"{share:.1f} % of one core")
    print(run("/bin/ps", "-axo", "pid,ppid,rss,%cpu,command", "-r")[:1800])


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


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true" or sys.platform != "darwin":
        print("This is only for GitHub's Macs: it types and clicks.")
        return 2
    from freefall_win import mac_app, settings

    print(
        "macOS",
        run("sw_vers", "-productVersion"),
        run("sysctl", "-n", "machdep.cpu.brand_string"),
        run("csrutil", "status"),
    )
    prepare()
    allow(mac_app.IDENTIFIER)
    for step in (keys, pictures):
        try:
            step()
        except Exception as exc:  # noqa: BLE001 - the rest is worth knowing too
            check(step.__name__, False, repr(exc))
    app = mac_app.install()
    check("macOS finds the app signed", not run("/usr/bin/codesign", "--verify", "--strict", str(app)))
    if pid := ask(app):
        shortcut(pid)
        at_rest(pid)
        leaves(app, pid)
    for name in ("app.log", "transcript.log", "crash.log"):
        path = settings.log_dir() / name
        print(f"---- {name}\n{path.read_text(encoding='utf-8')[-5000:] if path.is_file() else 'not there'}")
    if models := sys.argv[1:]:
        speech(models)
    print("problems:", problems or "none")
    return bool(problems)


if __name__ == "__main__":
    raise SystemExit(main())
