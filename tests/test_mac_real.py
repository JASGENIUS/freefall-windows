"""What only a real Mac can show. Everything happens in folders made for the test: no permission, key, screen or mouse
is touched."""

import json
import os
import plistlib
import subprocess
import sys
import venv
from pathlib import Path

import pytest

if sys.platform != "darwin":
    pytest.skip("needs a Mac", allow_module_level=True)

from freefall_win import mac, mac_app, trust_mac, update_helper

# Stands in for Freefall: says how it was started.
STAND_IN = "import json, sys; print(json.dumps([sys.prefix, sys.base_prefix, sys.executable, sys.argv[1:]]))"


@pytest.fixture
def home(tmp_path):
    """A user's folder with a Freefall in it that only says how it was started."""
    environment = tmp_path / "tools" / "freefall-win"
    venv.create(environment, symlinks=True)
    package = next((environment / "lib").glob("python3.*")) / "site-packages" / "freefall_win"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "main.py").write_text(STAND_IN, encoding="utf-8")
    mac_app.install(environment, tmp_path / "Freefall for Mac.app")
    return tmp_path


def start(home, *words):
    program = home / "Freefall for Mac.app" / "Contents" / mac_app.LAUNCHER
    env = os.environ | {"HOME": str(home), "FREEFALL_NO_ALERT": "1"}
    return subprocess.run([program, *words], env=env, capture_output=True, text=True, timeout=60, check=False)


def broken_off(home):
    """As the Mac went off in the middle of an update. Returns where the old Freefall waits, and the update's lock."""
    waits = home / "tools" / ".freefall-win-1a2b3c4d"
    (home / "tools" / "freefall-win").rename(waits)
    lock = home / "Library" / "Application Support" / "Freefall for Mac" / "updates" / "changing.lock"
    lock.parent.mkdir(parents=True)
    lock.touch()
    return waits, lock


def test_the_app_opens_the_installed_freefall(home):
    environment = home / "tools" / "freefall-win"

    done = start(home, update_helper.BY_HELPER)

    assert done.returncode == 0, done.stderr
    prefix, base, python, words = json.loads(done.stdout)
    assert Path(prefix) == environment and Path(python) == environment / "bin" / "python"
    assert Path(base).samefile(sys.base_prefix)  # so that updates find the Python outside the environment
    assert words == [update_helper.BY_HELPER]


def test_another_program_cannot_say_anything_to_it(home):
    done = start(home, "--ask", "delete everything", "-platformpluginpath", "/tmp/evil", "-c", "print(1)")

    assert done.returncode == 0 and json.loads(done.stdout)[3] == []


def test_macos_takes_the_app_as_signed_and_the_same_each_time(home, tmp_path):
    app = home / "Freefall for Mac.app"
    other = mac_app.install(tmp_path / "tools" / "freefall-win", tmp_path / "again" / "Freefall for Mac.app")

    def hash_of(place):
        said = subprocess.run([mac_app.CODESIGN, "-dvvv", place], capture_output=True, text=True, check=True).stderr
        return next(line for line in said.splitlines() if line.startswith("CDHash="))

    assert hash_of(app) == hash_of(other)
    assert plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["CFBundleIdentifier"] == mac_app.IDENTIFIER
    before = (app / "Contents" / mac_app.LAUNCHER).stat().st_mtime_ns
    mac_app.install(tmp_path / "tools" / "freefall-win", app)
    assert (app / "Contents" / mac_app.LAUNCHER).stat().st_mtime_ns == before


def test_an_update_that_broke_off_is_put_back_at_the_next_start(home):
    waits, _lock = broken_off(home)

    done = start(home)

    assert done.returncode == 0, done.stderr
    assert not waits.exists() and (home / "tools" / "freefall-win" / "pyvenv.cfg").is_file()


def test_an_update_that_is_still_at_work_is_left_alone(home):
    waits, lock = broken_off(home)
    held = update_helper.hold(lock)
    try:
        assert update_helper.hold(lock) is None  # nobody else gets it meanwhile
        done = start(home)
    finally:
        held.close()

    assert done.returncode == 1 and waits.exists() and "not complete" in done.stderr


def test_the_helper_waits_until_the_app_is_gone():
    app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])

    update_helper.MacApp(app.pid).wait()

    assert app.wait(5) == 0


def test_an_app_that_hangs_while_closing_is_ended(monkeypatch):
    monkeypatch.setattr(update_helper, "END_LIMIT_S", 0.3)
    app = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    update_helper.MacApp(app.pid).wait()

    assert app.wait(5) != 0


def test_an_app_that_is_gone_already_is_said():
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()

    with pytest.raises(OSError):
        update_helper.MacApp(gone.pid)


def test_macos_answers_the_questions_of_the_interface():
    assert mac.speech_threads() >= 1
    assert mac.cursor_pos() is not None
    assert isinstance(mac.holds_input(), bool) and isinstance(mac.animations_on(), bool)


def test_what_everybody_can_write_to_is_not_trusted():
    assert trust_mac.safe_owner(Path("/usr/bin/open")) and not trust_mac.safe_owner(Path("/private/tmp"))


# As in the app: the session has a thread of its own, and the main thread runs the windows. Nothing is typed. That macOS
# ends an app that asks on the wrong thread shows only in the opened app: tests/live_mac/run.py.
ASKS_FOR_KEYS = """
import sys, threading, Quartz
from freefall_win.mac_keys import make_input_backend
found = []
session = threading.Thread(target=lambda: found.append(make_input_backend(True).character_stroke("n")), daemon=True)
session.start()
for _ in range(100):
    if session.is_alive():
        Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.1, False)
print(found)
"""


def test_the_main_thread_says_which_key_types_a_letter():
    done = subprocess.run(
        [sys.executable, "-c", ASKS_FOR_KEYS], capture_output=True, text=True, timeout=60, check=False
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[(45, 0)]"
