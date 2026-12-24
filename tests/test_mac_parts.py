"""The parts of the Mac version that work the same on any computer: tested on Windows too, with stand-ins for macOS."""

import plistlib
import re
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from freefall.capture.backends import CaptureError
from freefall.types import DisplayGeometry
from PIL import Image

from freefall_win import (
    __version__,
    api_keys,
    claude_engine,
    first_run,
    leash,
    mac,
    mac_app,
    mac_permissions,
    mac_pictures,
    trust_mac,
    win32,
)
from freefall_win.ui import general_page

PACKAGE = Path(mac.__file__).parent
BIG = DisplayGeometry(1, 0, 0, 1440, 900, 2.0, True)
SMALL = DisplayGeometry(2, 1440, 100, 1000, 500, 1.0, False)


# ------------------------------------------------------------- both systems have the same calls
def test_windows_and_the_mac_have_every_call_the_interface_makes():
    used = {name for file in PACKAGE.rglob("*.py") for name in re.findall(r"\bdesk\.(\w+)", file.read_text("utf-8"))}

    assert len(used) > 15
    for name in used:
        assert hasattr(win32, name) and hasattr(mac, name), name


# ------------------------------------------------------------- the shortcut
@pytest.mark.parametrize("text", ["ctrl+space", "cmd+shift+f", "option+space", "ctrl+alt+7"])
def test_a_shortcut_that_leaves_everyday_keys_alone(text):
    assert not mac.is_in_the_way(*mac.parse_hotkey(text))


@pytest.mark.parametrize("text", ["cmd+space", "shift+space", "cmd+c", "ctrl+a", "shift+q"])
def test_a_shortcut_that_people_use_for_something_else(text):
    assert mac.is_in_the_way(*mac.parse_hotkey(text))


@pytest.mark.parametrize("text", ["space", "ctrl+nokey", "hyper+f", ""])
def test_no_shortcut(text):
    with pytest.raises(ValueError):
        mac.parse_hotkey(text)


def test_every_key_has_a_code_of_its_own():
    codes = [code for name, code in mac.KEYS.items() if name != "return"]

    assert len(codes) == len(set(codes)) and set("abcdefghijklmnopqrstuvwxyz0123456789") <= set(mac.KEYS)


def test_qt_calls_cmd_ctrl_and_ctrl_meta_on_a_mac(monkeypatch):
    monkeypatch.setattr(general_page, "QT_NAMES", {"cmd": "ctrl", "win": "ctrl", "ctrl": "meta", "option": "alt"})
    monkeypatch.setattr(general_page, "OUR_NAMES", {"ctrl": "cmd", "meta": "ctrl"})

    for text in ("ctrl+space", "cmd+shift+f", "ctrl+alt+k"):
        shown = general_page.shortcut_keys(text)
        assert mac.parse_hotkey(general_page.shortcut_text(shown)) == mac.parse_hotkey(text)
    assert general_page.shortcut_keys("ctrl+space").toString() == "Meta+Space"


# ------------------------------------------------------------- pictures
def test_one_display_fills_the_picture():
    assert mac_pictures.placed(BIG, [BIG], 1440) == ((1440, 900), [(0, 0, 1440, 900)])
    assert mac_pictures.placed(BIG, [BIG], 9999) == ((2880, 1800), [(0, 0, 2880, 1800)])  # sharp, never blown up


def test_all_displays_stand_where_they_stand_on_the_desk():
    whole = DisplayGeometry(0, 0, 0, 2440, 900, 1.0, False)

    size, boxes = mac_pictures.placed(whole, [BIG, SMALL], 2440)

    assert size == (2440, 900) and boxes == [(0, 0, 1440, 900), (1440, 100, 1000, 500)]


def test_the_pictures_are_put_together():
    colours = {1: "red", 2: "blue"}
    kit = SimpleNamespace(take=lambda wanted: [Image.new("RGB", size, colours[number]) for number, size in wanted])
    backend = mac_pictures.MacBackend(kit, lambda: [BIG, SMALL])

    whole = backend.grab(DisplayGeometry(0, 0, 0, 2440, 900, 1.0, False), 2440)

    seen = [whole.getpixel(at) for at in ((10, 10), (2000, 300), (2000, 50), (2000, 700))]
    assert seen == [(255, 0, 0), (0, 0, 255), (0, 0, 0), (0, 0, 0)]


def test_no_display_is_said():
    with pytest.raises(CaptureError, match="no display"):
        mac_pictures.MacBackend(SimpleNamespace(), list).grab(DisplayGeometry(0, 0, 0, 1, 1, 1.0, False), 100)


def test_macos_that_says_no_is_an_error_and_not_a_black_picture():
    answer = mac_pictures._Answer(lambda done: done(None, "not allowed"))

    with pytest.raises(CaptureError, match="not allowed"):
        answer.get("the picture")


# ------------------------------------------------------------- permissions
def permission(name, allowed):
    asked = []
    made = mac_permissions.Permission(name, "why", lambda: name in allowed, lambda: asked.append(name))
    return made, asked


@pytest.mark.parametrize(
    ("allowed", "acting", "named"),
    [
        ({"Screen", "Access"}, True, []),
        ({"Screen"}, True, ["Access"]),
        ({"Screen"}, False, []),  # Watch mode touches nothing
        (set(), True, ["Screen", "Access"]),
    ],
)
def test_what_is_missing_is_named(monkeypatch, allowed, acting, named):
    monkeypatch.setattr(mac_permissions, "SCREEN", permission("Screen", allowed)[0])
    monkeypatch.setattr(mac_permissions, "ACCESSIBILITY", permission("Access", allowed)[0])

    said = mac_permissions.problem(acting)

    assert bool(said) == bool(named) and all(name in said for name in named)


def test_the_page_follows_what_the_user_allows(qapp):
    from freefall_win.ui.permissions_page import PermissionsPage

    allowed = {"Microphone"}
    screen, asked = permission("Screen", allowed)
    page = PermissionsPage([screen, permission("Microphone", allowed)[0]])
    page.look()
    assert [b.isEnabled() for b in page.buttons] == [True, False]

    page.buttons[0].click()
    allowed.add("Screen")
    page.look()

    assert asked == ["Screen"] and page.buttons[0].text() == "Allowed" and not page.buttons[0].isEnabled()


# ------------------------------------------------------------- the app
@pytest.fixture
def signed(monkeypatch):
    """Stands in for codesign. Returns what it was asked to do."""
    calls = []
    monkeypatch.setattr(mac_app, "_sign", lambda *words: calls.append(words[0]) or True)
    return calls


def test_the_app_is_made_once_and_then_left_alone(tmp_path, signed):
    app, environment = tmp_path / "Applications" / "Freefall for Mac.app", tmp_path / "tools" / "freefall-win"

    assert mac_app.install(environment, app) == app
    launcher = app / "Contents" / mac_app.LAUNCHER
    launcher.write_bytes(launcher.read_bytes() + b"signature")  # codesign writes into it
    mac_app.install(environment, app)

    assert signed == ["--force", "--verify"] and launcher.read_bytes().endswith(b"signature")
    assert (app / "Contents" / mac_app.ENVIRONMENT).read_text("utf-8") == f"{environment}\n"
    assert [p.name for p in app.parent.iterdir()] == [app.name]


def test_a_better_launcher_is_put_in(tmp_path, signed, monkeypatch):
    app, better = mac_app.install(tmp_path / "env", tmp_path / "Freefall.app"), tmp_path / "better"
    better.mkdir()
    for name in ("launcher", "Freefall.icns"):
        (better / name).write_bytes((mac_app.HERE / name).read_bytes() + b"better")
    monkeypatch.setattr(mac_app, "HERE", better)

    mac_app.install(tmp_path / "env", app)

    assert (app / "Contents" / mac_app.LAUNCHER).read_bytes().endswith(b"better")


def test_an_app_that_was_damaged_is_made_again(tmp_path, signed):
    app = mac_app.install(tmp_path / "env", tmp_path / "Freefall.app")
    (app / "Contents" / mac_app.ENVIRONMENT).write_text("elsewhere\n")

    mac_app.install(tmp_path / "env", app)

    assert signed == ["--force", "--force"]
    assert (app / "Contents" / mac_app.ENVIRONMENT).read_text("utf-8") == f"{tmp_path / 'env'}\n"


def test_somebody_elses_app_is_not_touched(tmp_path, signed):
    other = tmp_path / "Freefall.app"
    other.mkdir()
    (other / "mine").write_text("keep")

    with pytest.raises(mac_app.AppError, match="another app"):
        mac_app.install(tmp_path / "env", other)

    assert (other / "mine").read_text() == "keep" and signed == []


def test_an_app_macos_will_not_sign_is_not_left_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(mac_app, "_sign", lambda *_words: False)

    with pytest.raises(mac_app.AppError, match="sign"):
        mac_app.install(tmp_path / "env", tmp_path / "Freefall.app")

    assert list(tmp_path.iterdir()) == []


def test_an_update_does_not_change_the_app_or_its_permissions(tmp_path):
    parts = mac_app.parts(tmp_path)
    info = plistlib.loads(parts[mac_app.INFO])

    assert __version__.encode() not in parts[mac_app.INFO]
    assert info["LSUIElement"] and info["NSMicrophoneUsageDescription"]
    assert parts[mac_app.ICON][:4] == b"icns"
    assert parts[mac_app.LAUNCHER][:4] == bytes.fromhex("cffaedfe")  # a 64-bit Mac program


# ------------------------------------------------------------- who can change a program
@pytest.mark.parametrize(
    ("owner", "group", "mode", "safe"),
    [
        (501, 20, 0o755, True),
        (0, 0, 0o755, True),
        (502, 20, 0o755, False),  # somebody else's
        (501, 20, 0o757, False),  # everybody can write
        (501, 20, 0o775, False),  # "staff": every user of the Mac is in it
        (501, 80, 0o775, True),  # administrators, as Homebrew has it
    ],
)
def test_a_program_that_others_can_change_is_not_trusted(monkeypatch, owner, group, mode, safe):
    monkeypatch.setattr(trust_mac.os, "getuid", lambda: 501, raising=False)
    found = SimpleNamespace(st_uid=owner, st_gid=group, st_mode=mode)

    assert trust_mac.safe_owner(SimpleNamespace(stat=lambda: found)) is safe


def test_a_program_that_is_not_there_is_not_trusted(tmp_path):
    assert not trust_mac.safe_owner(tmp_path / "gone")


def test_npms_claude_code_is_only_run_with_a_node_that_nobody_else_can_change(monkeypatch, tmp_path):
    claude, node = tmp_path / "claude", tmp_path / "node"
    claude.write_bytes(b"#!/usr/bin/env node\nconsole.log(1)\n")
    node.touch()
    monkeypatch.setattr(claude_engine, "IS_MAC", True)
    monkeypatch.setattr(claude_engine.shutil, "which", lambda name, path: str(node) if name == "node" else None)
    others: set[Path] = set()
    monkeypatch.setattr(claude_engine.trust, "available", lambda: True)
    monkeypatch.setattr(claude_engine.trust, "safe_owner", lambda place: place not in others)
    assert claude_engine.claude_problem(str(claude)) is None

    others.add(node)
    assert "will not run it" in claude_engine.claude_problem(str(claude))

    claude.write_bytes(b"\xcf\xfa\xed\xfe")  # a program of its own needs no Node
    assert claude_engine.claude_problem(str(claude)) is None


# ------------------------------------------------------------- keys
def test_on_a_mac_nobody_but_the_app_reads_or_saves_a_key(monkeypatch):
    """Setup and the test of an update run in plain Python, for which macOS would ask the user."""
    monkeypatch.setattr(api_keys, "IS_MAC", True)
    monkeypatch.setattr(first_run, "IS_MAC", True)
    monkeypatch.setattr(api_keys.credentials, "is_there", lambda _target: True)
    monkeypatch.setattr(api_keys.credentials, "read", lambda _target: pytest.fail("it was read"))
    said = []

    assert api_keys.source("gemini") == api_keys.SAVED
    assert first_run.enter_key("gemini", lambda _question: pytest.fail("it was asked for"), said.append) == 2
    assert "Settings" in said[0]


# ------------------------------------------------------------- the leash
def test_a_command_on_the_leash_ends_with_the_program_that_started_it(tmp_path):
    alive = tmp_path / "alive"
    command = f"import pathlib, time\nwhile True: pathlib.Path({str(alive)!r}).touch(); time.sleep(0.05)"
    process = subprocess.Popen(
        [sys.executable, "-I", leash.__file__, sys.executable, "-c", command], stdin=subprocess.PIPE
    )
    deadline = time.monotonic() + 20
    while not alive.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert alive.exists() and process.poll() is None

    process.stdin.close()  # as when Freefall is gone

    process.wait(20)
    alive.unlink()
    time.sleep(0.5)
    assert not alive.exists()


def test_the_leash_passes_on_how_the_command_ended():
    command = [sys.executable, "-I", leash.__file__, sys.executable, "-c", "print('hello'); raise SystemExit(3)"]
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    assert process.wait(30) == 3 and process.stdout.read().strip() == "hello"

    process.stdin.close()
    process.stdout.close()
