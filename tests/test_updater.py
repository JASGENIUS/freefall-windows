"""When Freefall updates itself. The clock, GitHub and the update are stand-ins; no thread or timer runs."""

from types import SimpleNamespace

import pytest

from freefall_win import __version__, updater, updates
from freefall_win.updater import Updater
from freefall_win.updates import INSTALLED, OTHER, SOURCE, Install, UpdateError


class World:
    def __init__(self):
        self.latest, self.now, self.idle = "9.0.0", 1000.0, True
        self.done, self.cards, self.offers, self.left = [], [], [], 0
        self.install, self.on_disk = Install(INSTALLED, updates.Path("tools")), "9.0.0"
        self.fetch_fails = self.gave_up = None
        self.result, self.waits, self.helpers = None, [], []
        self.gone, self.go_fails = [], False

    def find(self):
        self.done.append("check")
        if isinstance(self.latest, Exception):
            raise self.latest
        return self.latest

    def get(self, how):
        self.done.append(how)
        if self.fetch_fails:
            raise self.fetch_fails

    def hand_over(self, version, _install):
        self.done.append(f"change to {version}")
        helper = SimpleNamespace(kills=0)
        helper.kill = lambda: setattr(helper, "kills", helper.kills + 1)
        self.helpers.append(helper)
        return helper

    def go(self, helper):
        if self.go_fails:
            raise UpdateError("The update could not start.")
        self.gone.append(helper)


@pytest.fixture
def world(qapp, monkeypatch):
    world = World()
    monkeypatch.setattr(updates, "latest", world.find)
    monkeypatch.setattr(updates, "fetch", lambda _version, _stop: world.get("fetch"))
    monkeypatch.setattr(updates, "try_source", lambda _version, _stop: world.get("try source"))
    monkeypatch.setattr(updates, "hand_over", world.hand_over)
    monkeypatch.setattr(updates, "go", world.go)
    monkeypatch.setattr(updates, "find_install", lambda: world.install)
    monkeypatch.setattr(updates, "version_on_disk", lambda _folder: world.on_disk)
    monkeypatch.setattr(updates, "gave_up_on", lambda version: version == world.gave_up)
    monkeypatch.setattr(updates, "say_running", lambda: world.done.append("says it runs"))
    monkeypatch.setattr(updates, "last_result", lambda: world.result)
    monkeypatch.setattr(updater.time, "monotonic", lambda: world.now)
    monkeypatch.setattr(updater.threading, "Thread", lambda target, **_k: SimpleNamespace(start=target))
    monkeypatch.setattr(updater.QTimer, "singleShot", lambda ms, do: world.waits.append((ms, do)))
    return world


def make(world, *, automatic=True) -> Updater:
    made = Updater(lambda: world.idle)
    made.said.connect(lambda *card: world.cards.append(card))
    made.offered.connect(world.offers.append)
    made.leaving.connect(lambda: setattr(world, "left", world.left + 1))
    made.start(automatic)
    return made


def pass_time(world, made, seconds):
    """As the timer would: it looks every five seconds, while it runs."""
    for _ in range(int(seconds // 5)):
        world.now += 5
        if made._looks.isActive():
            made._look()


def test_a_new_release_is_fetched_and_changed_to_after_a_quiet_minute(world):
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 5)
    fetched = list(world.done)
    pass_time(world, made, 60)
    early = world.left
    pass_time(world, made, 5)

    assert fetched == ["check", "fetch"] and early == 0
    assert world.done[2:] == ["change to 9.0.0"] and world.left == 1 and world.cards == []


def test_nothing_happens_while_something_is_going_on(world):
    made = make(world)
    world.idle = False
    made._check_by_itself()
    pass_time(world, made, 600)
    during = list(world.done)
    world.idle = True
    pass_time(world, made, 40)
    world.idle = False  # a new request before the minute is over
    pass_time(world, made, 5)
    world.idle = True
    pass_time(world, made, 60)

    assert during == ["check"] and world.done == ["check", "fetch"] and world.left == 0
    pass_time(world, made, 5)
    assert world.left == 1


def test_a_request_in_the_last_moment_calls_the_change_off(world, monkeypatch):
    made = make(world)

    def hand_over(version, install):
        world.idle = False
        return world.hand_over(version, install)

    monkeypatch.setattr(updates, "hand_over", hand_over)
    made._check_by_itself()
    pass_time(world, made, 70)

    assert world.left == 0 and world.helpers[0].kills == 1 and world.gone == []
    world.idle = True
    monkeypatch.setattr(updates, "hand_over", world.hand_over)
    pass_time(world, made, 65)
    assert world.left == 1


def test_switching_it_off_in_the_last_moment_calls_the_change_off(world, monkeypatch):
    made = make(world)

    def hand_over(version, install):
        made.set_automatic(False)
        return world.hand_over(version, install)

    monkeypatch.setattr(updates, "hand_over", hand_over)
    made._check_by_itself()
    pass_time(world, made, 120)

    assert world.left == 0 and world.gone == [] and world.helpers[0].kills == 1


def test_freefall_stays_open_when_the_helper_does_not_answer(world):
    world.go_fails = True
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 120)

    assert world.left == 0 and world.gone == [] and len(world.helpers) == 1


def test_the_newest_version_is_left_alone(world):
    made = make(world)
    for world.latest in (__version__, "0.0.1", None):
        made._check_by_itself()
    pass_time(world, made, 120)

    assert set(world.done) == {"check"} and world.cards == []


def test_without_a_connection_nobody_is_bothered(world):
    world.latest = UpdateError("GitHub could not be reached.")
    made = make(world)
    made._check_by_itself()
    quiet = list(world.cards)
    made.ask()

    assert quiet == [] and world.cards[-1] == ("Update", "GitHub could not be reached.", "error")


def test_switched_off_it_asks_nobody_and_does_nothing_by_itself(world):
    made = make(world, automatic=False)
    made._check_by_itself()

    assert world.done == [] and not made._checks.isActive()


def test_switching_it_off_calls_off_an_update_that_waits(world):
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 10)
    made.set_automatic(False)
    pass_time(world, made, 120)

    assert world.done == ["check", "fetch"] and world.left == 0


def test_switched_off_a_check_by_hand_offers_the_version_and_a_second_click_installs_it(world):
    made = make(world, automatic=False)
    made.ask()
    offered = world.offers[-1], world.cards[-1][1], list(world.done)
    made.ask()
    pass_time(world, made, 10)

    assert offered[0] == "9.0.0" and '"Update to 9.0.0"' in offered[1] and offered[2] == ["check"]
    assert world.done == ["check", "fetch", "change to 9.0.0"] and world.left == 1 and world.offers[-1] == ""


def test_an_update_asked_for_is_fetched_at_once_and_waits_only_for_the_task(world):
    made = make(world)
    world.idle = False
    made.ask()
    at_once = list(world.done)
    made.ask()  # and asking again says how far it is
    pass_time(world, made, 60)

    assert at_once == ["check", "fetch"] and world.left == 0
    assert world.cards[-1][1] == (
        "Version 9.0.0 is ready. Freefall restarts when nothing is running and its settings are closed."
    )
    world.idle = True
    pass_time(world, made, 10)
    assert world.left == 1


def test_a_check_by_hand_says_when_there_is_nothing_newer(world):
    world.latest = __version__
    made = make(world)
    made.ask()

    assert world.cards[-1] == ("Update", f"Version {__version__} is the newest one.", "done")


def test_a_download_that_fails_is_tried_again_hours_later(world):
    world.fetch_fails = UpdateError("Version 9.0.0 could not be downloaded.")
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 5)
    for _ in range(updater.CHECKS_LEFT_OUT):
        made._check_by_itself()
    meanwhile = list(world.done)
    made._check_by_itself()

    assert meanwhile == ["check", "fetch"] and world.done == ["check", "fetch", "check"] and world.cards == []


def test_a_version_that_kept_failing_is_only_offered(world):
    world.gave_up = "9.0.0"
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 120)
    by_itself = list(world.done)
    made.ask()
    pass_time(world, made, 10)

    assert by_itself == ["check"] and world.offers[0] == "9.0.0" and world.left == 1


def test_a_source_folder_with_the_released_code_only_needs_a_restart(world):
    world.install = Install(SOURCE, updates.Path("code") / "freefall_win")
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 70)

    assert world.done == ["check", "try source", "change to 9.0.0"] and world.left == 1


@pytest.mark.parametrize("on_disk", ["8.9.9", "9.1.0", ""])
def test_a_source_folder_with_other_code_is_left_alone(world, on_disk):
    world.install, world.on_disk = Install(SOURCE, updates.Path("code") / "freefall_win"), on_disk
    made = make(world)
    made._check_by_itself()
    pass_time(world, made, 120)
    quiet = list(world.cards)
    made.ask()

    assert set(world.done) == {"check"} and quiet == [] and "update that folder" in world.cards[-1][1]


def test_a_copy_installed_another_way_is_left_to_the_user(world):
    world.install = Install(OTHER, updates.Path("x"))
    made = make(world)
    made._check_by_itself()
    made.ask()

    assert world.done == ["check", "check"] and "the way you installed it" in world.cards[-1][1]


@pytest.mark.parametrize(
    ("result", "label", "tone"), [(("updated", "9.0.0"), "Updated", "done"), (("failed", "9.0.0"), "Update", "error")]
)
def test_after_the_change_the_card_says_how_it_went(world, result, label, tone):
    world.result = result
    make(world)
    after_ms, up = world.waits[0]
    up()

    assert after_ms == updater.UP_AFTER_MS and world.done == ["says it runs"]
    assert (world.cards[0][0], world.cards[0][2]) == (label, tone) and "9.0.0" in world.cards[0][1]


def test_once_freefall_closes_nothing_goes_on(world):
    made = make(world)
    made._check_by_itself()
    made.stop()
    made._on_finished(world.done.append, "late")
    world.waits[0][1]()

    assert world.done == ["check"] and not made._looks.isActive() and not made._checks.isActive()


def test_a_surprise_in_the_background_is_kept_from_the_user(world):
    world.latest = RuntimeError("surprise")
    made = make(world)
    made._check_by_itself()
    quiet = list(world.cards)
    made.ask()

    assert quiet == [] and "app.log" in world.cards[-1][1]
