"""Stand-ins for the screen, the input devices and the brain, so session tests touch neither."""

from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace
from typing import ClassVar, Self

from freefall.types import DisplayGeometry, Frame
from websockets.asyncio.server import serve

from freefall_win import protocol
from freefall_win import session as session_module
from freefall_win.pointer_loan import BORROWING_VERBS, PointerLoan

TOKEN = "k" * 64
DISPLAY = DisplayGeometry(1, 0, 0, 1920, 1080, 1.0)
SIDE_DISPLAY = DisplayGeometry(2, -1920, 0, 1920, 1080, 1.0, is_main=False)


class FakeCapturer:
    made: ClassVar[list[FakeCapturer]] = []
    blind: ClassVar[bool] = False  # no picture comes when one is asked for

    def __init__(self, _backend, display, clock, ring, *, on_frame, on_capture_lost=None, **_options):
        self.display, self.ring, self.on_frame, self.on_capture_lost = display, ring, on_frame, on_capture_lost
        self.clock, self.stopped = clock, False
        self.max_edge, self.fps = _options.get("max_edge"), _options.get("fps")
        self.last_error, self.changed_at = None, None
        self.taken_at = 0.5
        self.resting = True
        self.asked: list[str] = []  # "resume", "look" and "rest", in the order the session said them
        FakeCapturer.made.append(self)

    def resume(self):
        self.asked.append("resume")
        resting, self.resting = self.resting, False
        if resting and not FakeCapturer.blind:
            self.taken_at = self.clock.now()
            self.emit()

    def look(self):
        self.asked.append("look")

    def rest(self):
        self.asked.append("rest")
        self.resting = True

    def start(self):
        return self

    def stop(self):
        self.stopped = True

    def fail(self, reason: str) -> None:
        """A grab failed, as when the screen locks: upstream's capture loop gives up after one."""
        self.last_error = reason
        self.on_capture_lost()

    def emit(self) -> Frame:
        """Capture one frame, as the capture thread would."""
        frame = self.ring.push(Frame(b"jpeg-bytes", 1280, 720, self.taken_at, display=self.display))
        self.on_frame(frame)
        return frame


class FakeMonitor:
    made: ClassVar[list[FakeMonitor]] = []
    start_error: ClassVar[str | None] = None  # what start() fails with, if anything

    def __init__(self, killswitch, on_user_input, on_kill):
        self.killswitch, self.on_user_input, self.on_kill = killswitch, on_user_input, on_kill
        self.error = None
        self.running = False
        FakeMonitor.made.append(self)

    def start(self):
        self.error = FakeMonitor.start_error
        self.running = self.error is None
        return self

    def stop(self):
        self.running = False


class FakeMouse:
    """The one mouse pointer of the desktop, and every time something other than the user put it somewhere."""

    HOME: ClassVar[tuple[int, int]] = (500, 400)  # where the user has it
    TARGET: ClassVar[tuple[int, int]] = (16, 16)  # where a line that uses the pointer takes it
    at: ClassVar[tuple[int, int]] = HOME
    puts: ClassVar[list[tuple[int, int]]] = []

    @classmethod
    def where(cls) -> tuple[int, int]:
        return cls.at

    @classmethod
    def put(cls, x: int, y: int) -> None:
        cls.at = (x, y)
        cls.puts.append((x, y))


class FakeExecutor:
    made: ClassVar[list[FakeExecutor]] = []

    def __init__(self, backend, _clock, killswitch, *, live):
        self.backend, self.killswitch, self.live = backend, killswitch, live
        self.ran: list[str] = []
        self.during = None  # called while a command runs
        self.error = None
        self.raises = None
        self.releases = 0
        self.held = SimpleNamespace(button=None, keys=[])
        FakeExecutor.made.append(self)

    async def execute(self, command, _frame):
        self.ran.append(type(command).__name__)
        if command.verb in BORROWING_VERBS:
            FakeMouse.at = FakeMouse.TARGET  # a click happens under the one real pointer
        if self.during is not None:
            await self.during() if asyncio.iscoroutinefunction(self.during) else self.during()
        if self.raises is not None:
            raise self.raises
        await asyncio.sleep(0)
        return SimpleNamespace(error=self.error)

    def release_all(self):
        self.releases += 1
        return []


def install(monkeypatch, displays=(DISPLAY,)):
    """Replace the session's screen and input with the stand-ins above."""
    for fake in (FakeCapturer, FakeMonitor, FakeExecutor):
        fake.made = []
    FakeMonitor.start_error, FakeCapturer.blind = None, False
    FakeMouse.at, FakeMouse.puts = FakeMouse.HOME, []
    monkeypatch.setattr(session_module, "PointerLoan", lambda: PointerLoan(FakeMouse.where, FakeMouse.put))
    monkeypatch.setattr(session_module.win32, "typing_picks_an_icon", lambda: False)
    monkeypatch.setattr(session_module, "ScreenWatch", FakeCapturer)
    monkeypatch.setattr(session_module, "PICTURE_WAIT_S", 0.3)
    monkeypatch.setattr(session_module.win32, "holds_input", lambda: False)
    monkeypatch.setattr(session_module.win32, "meant_for_us", lambda _kind: False)
    monkeypatch.setattr(session_module, "UserInputMonitor", FakeMonitor)
    monkeypatch.setattr(session_module, "Executor", FakeExecutor)
    monkeypatch.setattr(session_module, "make_input_backend", lambda live: f"input(live={live})")
    monkeypatch.setattr(session_module, "make_backend", lambda _name: None)
    monkeypatch.setattr(session_module, "list_displays", lambda: list(displays))
    monkeypatch.setattr(session_module, "pick_display", lambda index: displays[max(index, 1) - 1])


def brain_says(kind: str, **data) -> str:
    return json.dumps({"type": kind, "id": "b_1", "session": "s1", "ts": 0.0, "data": data})


class Brain:
    """A scripted brain on a loopback port. `script(brain, ws)` runs after the handshake."""

    def __init__(self, script=None, *, token: str = TOKEN, provider: str = "fake:demo"):
        self.script, self.token, self.provider = script, token, provider
        self.received: list[protocol.Envelope] = []
        self.media: list[bytes] = []
        self.create: dict = {}
        self.script_error: Exception | None = None  # the server keeps what a script raises to itself

    async def handle(self, ws) -> None:
        self.create = protocol.decode(await ws.recv()).data
        proof = protocol.owner_proof(self.token, protocol.OWNER_BRAIN_ROLE, self.create["owner_nonce"])
        await ws.send(brain_says("session.created", session="s1", provider=self.provider, owner_proof=proof))
        reader = asyncio.ensure_future(self._collect(ws))
        try:
            if self.script is not None:
                async with asyncio.timeout(5):  # the client starts capture once it has checked our proof
                    while not FakeCapturer.made:
                        await asyncio.sleep(0.005)
                await self.script(self, ws)
        except Exception as exc:  # noqa: BLE001 - handed to the test by check()
            self.script_error = exc
        finally:
            await ws.close()
            await reader

    async def _collect(self, ws) -> None:
        async for raw in ws:
            if isinstance(raw, bytes):
                self.media.append(raw)
            else:
                self.received.append(protocol.decode(raw))

    def check(self) -> None:
        """Fail the test when a check inside its script failed."""
        if self.script_error is not None:
            raise self.script_error

    async def wait_for(self, kind: str, count: int = 1, timeout: float = 5.0) -> protocol.Envelope:
        async with asyncio.timeout(timeout):
            while len(self.of(kind)) < count:
                await asyncio.sleep(0.005)
        return self.of(kind)[count - 1]

    def of(self, kind: str) -> list[protocol.Envelope]:
        return [e for e in self.received if e.type == kind]


class BrainThread:
    """A Brain served from its own thread, for code that brings its own event loop."""

    def __init__(self, brain: Brain):
        self.brain = brain
        self.port = 0
        self._up = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._done: asyncio.Event | None = None
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), daemon=True)

    async def _main(self) -> None:
        self._loop, self._done = asyncio.get_running_loop(), asyncio.Event()
        async with serve(self.brain.handle, "127.0.0.1", 0) as server:
            self.port = server.sockets[0].getsockname()[1]
            self._up.set()
            await self._done.wait()

    def __enter__(self) -> Self:
        self._thread.start()
        assert self._up.wait(5)
        return self

    def __exit__(self, *_exc) -> None:
        self._loop.call_soon_threadsafe(self._done.set)
        self._thread.join(5)
