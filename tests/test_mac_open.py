"""Opening something by its name on a Mac. The folders are made for the test, and nothing is opened."""

from pathlib import Path

import pytest
from fakes import Brain, FakeCapturer, FakeExecutor, brain_says, install
from test_session import results, run

from freefall_win import claude_engine, mac_open, protocol
from freefall_win import session as session_module
from freefall_win.mac_open import APP, FOLDER, LINK, Target


@pytest.fixture
def mac(tmp_path):
    """Returns `find` on a Mac with a few apps."""
    apps, home = tmp_path / "Applications", tmp_path / "home"
    for name in (
        "Notes",
        "Safari",
        "Google Chrome",
        "Google Chrome Canary",
        "Microsoft Word",
        "Microsoft Excel",
        "System Settings",
        "zoom.us",
        "Adobe Photoshop 2026/Adobe Photoshop 2026",
    ):
        (apps / f"{name}.app" / "Contents").mkdir(parents=True)
    (home / "Applications" / "My Tool.app" / "Contents").mkdir(parents=True)
    (home / "Downloads").mkdir()
    (home / "Downloads" / "Notes.app" / "Contents").mkdir(parents=True)
    (home / "report.txt").write_text("a file")

    def find(name):
        found = mac_open.find(name, home, [str(apps), str(tmp_path / "not there")])
        return found and Target(found.kind, found.where.replace("\\", "/").replace(tmp_path.as_posix(), ""))

    return find


@pytest.mark.parametrize(
    ("said", "app"),
    [
        ("Notes", "Notes"),
        ("notes.app", "Notes"),
        (" safari ", "Safari"),
        ("chrome", "Google Chrome"),  # not Canary
        ("Word", "Microsoft Word"),
        ("zoom", "zoom.us"),
        ("photoshop", "Adobe Photoshop 2026/Adobe Photoshop 2026"),
        ("settings", "System Settings"),
        ("System Preferences", "System Settings"),
    ],
)
def test_an_app_is_found_by_what_people_call_it(mac, said, app):
    assert mac(said) == Target(APP, f"/Applications/{app}.app")


def test_an_app_of_the_users_own_is_found(mac):
    assert mac("my tool") == Target(APP, "/home/Applications/My Tool.app")


@pytest.mark.parametrize("said", ["YouTube", "microsoft", "", " ", ".", "../../etc", "no such app"])
def test_what_is_not_here_or_could_be_several_is_not_guessed(mac, said):
    assert mac(said) is None


def test_a_folder_is_opened_but_never_a_file_or_a_program_by_its_path(mac, tmp_path):
    assert mac("Downloads") == mac("~/Downloads") == Target(FOLDER, "/home/Downloads")
    assert mac("~") == Target(FOLDER, "/home")
    assert mac("~/report.txt") is None and mac("~/Downloads/Notes.app") is None and mac("~/missing") is None


def test_pages_and_mail_are_opened_and_other_addresses_are_not(mac):
    assert mac("https://example.com/a?b=1") == Target(LINK, "https://example.com/a?b=1")
    assert mac("youtube.com") == Target(LINK, "https://youtube.com")
    assert mac("mailto:a@example.com") == Target(LINK, "mailto:a@example.com")
    for address in ("file:///etc/passwd", "javascript:alert(1)", "ssh://example.com", "x-apple.systempreferences:"):
        assert mac(address) is None


def lines(monkeypatch, *wanted, is_mac=True):
    """Run these lines in Act mode. Returns what was opened or copied, and the brain."""
    install(monkeypatch)
    done = []

    def note(verb, args, image):
        done.append((verb, args.get("text"), image))
        return "open_not_found" if args.get("text") == "Nothing" else None

    monkeypatch.setattr(session_module, "IS_MAC", is_mac)
    monkeypatch.setattr(mac_open, "run", note)

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        for number, (line, more) in enumerate(wanted, 1):
            command = {"cmd_id": f"c{number}", "line": line, "seq": frame.seq, "frame_seq": frame.seq, "mode": "drive"}
            await ws.send(brain_says("computer.commands", cmds=[command | more]))
            await brain.wait_for("computer.command.results", count=number)

    brain = Brain(script)
    run(brain, mode=protocol.MODE_DRIVE)
    return done, results(brain)


def test_the_mac_opens_and_copies_and_everything_else_goes_to_the_mouse_and_keyboard(monkeypatch):
    picture = {"png": "AAAA", "width": 2, "height": 2}

    done, said = lines(
        monkeypatch,
        ('open "Notes"', {}),
        ("copy 0 0 20 20", {"image": picture}),
        ('open "Nothing"', {}),
        ("press a", {}),
    )

    assert done == [("open", "Notes", None), ("copy", None, picture), ("open", "Nothing", None)]
    assert [said[f"c{n}"]["ok"] for n in (1, 2, 3, 4)] == [True, True, False, True]
    assert said["c3"]["error"] == "open_not_found" and FakeExecutor.made[0].ran == ["Command"]


def test_on_windows_they_go_where_they_always_did(monkeypatch):
    done, _said = lines(monkeypatch, ('open "Notes"', {}), is_mac=False)

    assert done == [] and FakeExecutor.made[0].ran == ["Command"]


@pytest.mark.parametrize("is_mac", [True, False])
def test_the_brain_hears_which_system_it_works_on(monkeypatch, is_mac):
    monkeypatch.setattr(protocol, "IS_MAC", is_mac)
    asked = {"mode": protocol.MODE_DRY_RUN, "displays": [], "owner_token": None, "nonce": None, "drive_consent": False}

    assert protocol.session_create(client="test", **asked)["platform"] == ("macos" if is_mac else "windows")


def test_claude_code_is_told_to_open_things_by_name():
    assert 'open "Safari"' in claude_engine.MAC_NOTES and "open_not_found" in claude_engine.MAC_NOTES


def test_nothing_waits_for_an_app_on_the_thread_that_listens(monkeypatch):
    """Opening takes seconds. The session has to hear a stop meanwhile."""
    import threading

    on = []
    install(monkeypatch)
    monkeypatch.setattr(session_module, "IS_MAC", True)
    monkeypatch.setattr(mac_open, "run", lambda *_a: on.append(threading.current_thread()))

    async def script(brain, ws):
        frame = FakeCapturer.made[0].emit()
        await ws.send(
            brain_says(
                "computer.commands", cmds=[{"cmd_id": "c1", "line": 'open "Notes"', "seq": frame.seq, "mode": "drive"}]
            )
        )
        await brain.wait_for("computer.command.results")
        on.append(threading.current_thread())

    run(Brain(script), mode=protocol.MODE_DRIVE)

    assert len(on) == 2 and on[0] is not on[1]


def test_a_folder_that_may_not_be_looked_into_is_not_found(tmp_path, monkeypatch):
    closed = tmp_path / "closed"
    closed.mkdir()
    look = Path.exists

    def refuse(self, **options):
        if self.parent == closed:
            raise PermissionError(13, "Permission denied", str(self))
        return look(self, **options)

    monkeypatch.setattr(Path, "exists", refuse)
    assert mac_open.find("~/closed", home=tmp_path) is None


def test_a_folder_is_judged_by_where_it_really_is(tmp_path, monkeypatch):
    app, disguise = tmp_path / "Tool.app", tmp_path / "Papers"
    app.mkdir()
    disguise.mkdir()
    really = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, **options: app if self == disguise else really(self, **options))
    assert mac_open.find("~/Papers", home=tmp_path) is None
