"""The session on a thread of its own, for the windows to talk to."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Sequence
from typing import Any

from websockets.exceptions import ConnectionClosed

from . import events
from .events import EventSink, UiEvent
from .session import Session, SessionConfig


class SessionRunner:
    """A Session on its own thread, with calls any thread may make."""

    def __init__(self, cfg: SessionConfig, sink: EventSink):
        self._cfg = cfg
        self._sink = sink
        self._loop: asyncio.AbstractEventLoop | None = None
        self._session: Session | None = None
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._main, name="freefall-session", daemon=True)

    def start(self) -> SessionRunner:
        self._thread.start()
        self._ready.wait(5.0)
        return self

    def _main(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._session = Session(self._cfg, self._sink)
        self._ready.set()
        try:
            self._loop.run_until_complete(self._session.run())
        finally:
            self._loop.close()

    def _call(self, name: str, *args: Any) -> None:
        if self._loop is None or self._session is None or self._loop.is_closed():
            return
        coroutine = getattr(self._session, name)(*args)
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        except RuntimeError:  # the loop closed between the check and the call
            coroutine.close()
            return
        future.add_done_callback(self._report)

    def _report(self, future: Any) -> None:
        if future.cancelled():
            return
        exc = future.exception()
        if exc is not None and not isinstance(exc, ConnectionClosed):
            self._sink(UiEvent(events.ERROR, f"{type(exc).__name__}: {exc}", {"code": "client"}))

    def prepare(self) -> None:
        self._call("prepare")

    def submit(self, text: str) -> None:
        self._call("submit", text)

    def confirm(self, confirm_id: str, approved: bool) -> None:
        self._call("confirm", confirm_id, approved)

    def stop_task(self) -> None:
        self._call("stop_task")

    def steps_announced(self, lines: Sequence[str]) -> None:
        self._call("steps_announced", lines)

    def hold_steps(self, holding: bool) -> None:
        self._call("hold_steps", holding)

    def return_pointer(self) -> None:
        self._call("return_pointer")

    def audio(self, pcm: bytes) -> None:
        self._call("audio", pcm)

    def audio_end(self) -> None:
        self._call("audio_end")

    def close(self) -> None:
        self._call("close")
        self._thread.join(timeout=5.0)
