"""Posting keys on a Mac without being ended for it.

To press a letter, upstream first asks macOS which key types it on the user's keyboard. macOS answers that on the main
thread only, and ends a program that asks on another one. Freefall's session has a thread of its own, so the question
goes to the main thread and the session waits for the answer. The keys themselves may be posted from any thread.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as NoAnswer
from typing import Any

from freefall.act import backend

ANSWER_S = 3.0  # the windows are busy for a part of a second at most


def make_input_backend(live: bool) -> Any:
    if live and sys.platform == "darwin":
        from freefall.act.quartz import QuartzBackend

        return with_keys_from_main(QuartzBackend)()
    return backend.make_input_backend(live)


def with_keys_from_main(upstreams: type) -> type:
    class KeysFromMain(upstreams):
        def character_stroke(self, key: str) -> tuple[int, int]:
            return on_main_thread(lambda: super(KeysFromMain, self).character_stroke(key))

    return KeysFromMain


def on_main_thread(work: Callable[[], Any], limit_s: float = ANSWER_S) -> Any:
    """What `work` returns or raises there. A TimeoutError when the main thread does not get to it."""
    if _on_main():
        return work()
    answer: Future[Any] = Future()

    def there() -> None:
        if not answer.set_running_or_notify_cancel():
            return  # nobody waits any more
        try:
            answer.set_result(work())
        except Exception as exc:  # noqa: BLE001 - said to whoever asked
            answer.set_exception(exc)

    _queue(there)
    try:
        return answer.result(limit_s)
    except NoAnswer:
        if answer.done() and not answer.cancelled():
            raise  # the work's own
        answer.cancel()
        raise TimeoutError("Freefall's windows did not answer in time, so the key was not pressed") from None


def _on_main() -> bool:
    from Foundation import NSThread

    return bool(NSThread.isMainThread())


def _queue(work: Callable[[], None]) -> None:
    from Foundation import NSOperationQueue

    NSOperationQueue.mainQueue().addOperationWithBlock_(work)
