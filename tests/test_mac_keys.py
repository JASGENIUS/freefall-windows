"""Which key types a letter is asked on the main thread: macOS ends a program that asks anywhere else."""

import threading

import pytest

from freefall_win import mac_keys, session


@pytest.fixture
def queue(monkeypatch):
    """A main thread that does what it is given when the test says so."""
    waiting = []
    monkeypatch.setattr(mac_keys, "_on_main", lambda: False)
    monkeypatch.setattr(mac_keys, "_queue", waiting.append)
    return waiting


def soon(waiting):
    """The main thread, as another thread here."""

    def work():
        while not waiting:
            pass
        waiting.pop()()

    helper = threading.Thread(target=work, name="main-stand-in", daemon=True)
    helper.start()
    return helper


def test_what_is_asked_runs_on_the_main_thread(queue):
    helper = soon(queue)

    assert mac_keys.on_main_thread(lambda: threading.current_thread().name) == "main-stand-in"
    helper.join(5)


def test_what_goes_wrong_there_is_said_here(queue):
    def no_such_key():
        raise ValueError("unavailable key in active layout")

    helper = soon(queue)

    with pytest.raises(ValueError, match="unavailable key"):
        mac_keys.on_main_thread(no_such_key)
    helper.join(5)


def test_a_main_thread_that_does_not_answer_holds_nothing_up(queue):
    ran = []

    with pytest.raises(TimeoutError, match="did not answer"):
        mac_keys.on_main_thread(lambda: ran.append(1), limit_s=0.01)

    queue.pop()()  # it gets to it after all, when nobody waits any more
    assert ran == []


def test_on_the_main_thread_itself_nothing_waits(monkeypatch):
    monkeypatch.setattr(mac_keys, "_on_main", lambda: True)
    monkeypatch.setattr(mac_keys, "_queue", lambda _work: pytest.fail("it would wait for itself"))

    assert mac_keys.on_main_thread(lambda: 45) == 45


def test_a_letter_is_looked_up_on_the_main_thread(monkeypatch):
    class Upstreams:
        def character_stroke(self, key):
            return threading.current_thread().name, key

    monkeypatch.setattr(mac_keys, "on_main_thread", lambda work: ("main", work()))

    assert mac_keys.with_keys_from_main(Upstreams)().character_stroke("n")[0] == "main"


def test_the_session_uses_it():
    assert session.make_input_backend is mac_keys.make_input_backend
    assert mac_keys.make_input_backend(False).name == "dry-run"
