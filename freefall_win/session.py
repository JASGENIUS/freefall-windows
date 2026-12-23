"""One client session with the brain.

Sends screen frames, runs the brain's command lines (really, in Drive; as a
plan only, in Dry-run), answers confirmations and reports what happens to the
interface. Runs on an asyncio loop; `SessionRunner` puts that loop on a thread
and gives the interface thread-safe calls.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from freefall.act.backend import make_input_backend
from freefall.act.executor import Executor
from freefall.act.interrupt import UserInputMonitor
from freefall.act.mapping import Mapping
from freefall.capture.backends import make_backend
from freefall.capture.displays import cursor_position, display_at, list_displays, pick_display
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import Command, parse_line
from freefall.safety.killswitch import KillSwitch
from freefall.types import DisplayGeometry, Frame
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from . import CLIENT_NAME, events, pause, pointer_loan, protocol, win32
from .events import EventSink, UiEvent
from .pointer_loan import BORROWING_VERBS, PointerLoan
from .screen import LONG_WAIT_MS, PlannerCall, ScreenWatch, Step, wait_for_screen

CAPTURE_FPS = 4.0
CAPTURE_FPS_ALL = 3.0  # grabbing the whole desktop costs about twice as much
HOLD_STEPS_S = 30.0  # by then the planner has read what the user said
PICTURE_WAIT_S = 3.0  # a request waits this long for a picture taken after it was made: enough for one retry
CAPTURE_MAX_EDGE = 1280
CAPTURE_MAX_EDGE_ALL = 2560  # every display in one picture: as sharp per display as one alone, up to this
CAPTURE_JPEG_QUALITY = 70
FRAME_RING_SIZE = 32
FRAME_BACKLOG = 2  # frames waiting to be sent; older ones are dropped
CAPTURE_RETRY_S = 1.0  # wait before starting capture again; doubles with each failure in a row
CAPTURE_RETRY_MAX_S = 10.0
CAPTURE_RETRY_DOUBLINGS = 4
CAPTURE_STOPPED = "Screen capture stopped. Freefall keeps trying to get it back."
BLIND = "Freefall cannot see the screen right now. It may be locked or asleep. Try again once it is back."
POINTER_LEAD_S = 0.09  # in Act mode the pointer overlay gets this long to reach a target before the click
HANDSHAKE_TIMEOUT_S = 10.0
BRAIN_WAITS_S = 30  # upstream's limit for one line; a paused line has to be answered before it
MAX_MESSAGE_BYTES = 8 << 20
RESTING_LABELS = frozenset({"Listening", "Paused", "Idle"})
WORKING = "Working"  # the brain's label while it sends steps
TAKEOVER_KINDS = frozenset({"key_down", "mouse_down"})
TOOK_OVER = "Stopped: you took over."
NO_TEXT_FIELD = (
    "not typed: the desktop is in front, so these letters would pick one of its icons and Enter would open it. "
    "Bring up the window they are meant for, look, then type."
)
HELD_BACK = (
    "held: this line did not run, nor did any after it, because the user just said something. You get their message "
    "right after this: read it first, then go on."
)
PAUSED_WHY = "Waiting for you to finish. It carries on by itself."

POINTER_VERBS = frozenset({"move", "click", "double", "scroll"})

DISPLAY_UNDER_POINTER = 0
DISPLAY_ALL = -1  # every display, as one picture of the whole desktop
WHOLE_DESKTOP_ID = 0  # the id the whole desktop goes by; Windows numbers real displays from 1

VIA_DRY_RUN = "dry-run"
VIA_INPUT = "hid-events"

NOT_OUR_BRAIN = (
    "The program at the brain's address did not prove it is the brain this app started, so nothing was sent."
)


@dataclass(frozen=True)
class SessionConfig:
    url: str
    owner_token: str
    mode: str = protocol.MODE_DRY_RUN
    drive_consent: bool = False
    # 0: the display the pointer is on when a request starts. N: the Nth display, main first.
    # -1: every display at once.
    display: int = DISPLAY_UNDER_POINTER
    confirmations: bool = True  # False: the safety gate stops asking before steps it finds risky
    # The planner can look again and carry on after the user used the computer. Without it, that ends the task.
    resumes: bool = False


def capture_retry_delay(failures: int) -> float:
    """How long to wait before capture attempt number `failures` + 1."""
    doublings = min(max(failures, 1) - 1, CAPTURE_RETRY_DOUBLINGS)
    return min(CAPTURE_RETRY_MAX_S, CAPTURE_RETRY_S * 2**doublings)


def pointer_path(line: str, frame: Frame | None) -> list[tuple[float, float]]:
    """The desktop points a line moves the pointer through; empty when it points nowhere."""
    if frame is None:
        return []
    try:
        cmd = parse_line(line, width=frame.width, height=frame.height)
    except Exception:  # noqa: BLE001 - a line that does not parse points nowhere; running it reports the error
        return []
    if not isinstance(cmd, Command):
        return []
    mapping, args = Mapping.for_frame(frame), cmd.args
    if cmd.verb == "drag":
        return [mapping.to_global(args["x1"], args["y1"]), mapping.to_global(args["x2"], args["y2"])]
    if cmd.verb in POINTER_VERBS:
        return [mapping.to_global(args["x"], args["y"])]
    return []


def whole_desktop(displays: list[DisplayGeometry]) -> DisplayGeometry:
    """One display covering every real one: what "all displays" captures and plans on."""
    left, top = min(d.x for d in displays), min(d.y for d in displays)
    right = max(d.x + d.width_pt for d in displays)
    bottom = max(d.y + d.height_pt for d in displays)
    return DisplayGeometry(WHOLE_DESKTOP_ID, left, top, right - left, bottom - top, 1.0, False)


def chosen_display(index: int, displays: list[DisplayGeometry] | None = None) -> DisplayGeometry:
    """The display a setting means. Raises RuntimeError when no display is active."""
    if index != DISPLAY_ALL:
        return pick_display(index)
    displays = displays if displays is not None else list_displays()
    if not displays:
        raise RuntimeError("No active display: the screen is asleep or locked.")
    return displays[0] if len(displays) == 1 else whole_desktop(displays)


def capture_edge(target: DisplayGeometry, displays: list[DisplayGeometry]) -> int:
    """The longest edge, in pixels, of the pictures taken of `target`.

    A picture of the whole desktop is larger, so that the largest display in
    it keeps the detail it has when captured alone (up to the cap). Smaller
    displays beside it are drawn at the same scale, so they get less."""
    if target.display_id != WHOLE_DESKTOP_ID or not displays:
        return CAPTURE_MAX_EDGE
    largest = max(max(d.width_pt, d.height_pt) for d in displays)
    edge = round(max(target.width_pt, target.height_pt) * CAPTURE_MAX_EDGE / largest)
    return max(CAPTURE_MAX_EDGE, min(CAPTURE_MAX_EDGE_ALL, edge))


def pointer_home(display: int) -> tuple[float, float]:
    """Where Freefall's pointer starts a request, in desktop pixels: where the
    mouse is, unless a fixed display was chosen and the mouse is on another
    one. Then it starts in the middle of the chosen display, where the work
    happens and the user is looking."""
    x, y = cursor_position()
    if display in (DISPLAY_UNDER_POINTER, DISPLAY_ALL):
        return x, y
    try:
        chosen = pick_display(display)
    except RuntimeError:  # no display is active (asleep or locked)
        return x, y
    if chosen.x <= x < chosen.x + chosen.width_pt and chosen.y <= y < chosen.y + chosen.height_pt:
        return x, y
    return chosen.x + chosen.width_pt / 2, chosen.y + chosen.height_pt / 2


def display_info(d: DisplayGeometry) -> protocol.DisplayInfo:
    return protocol.DisplayInfo(d.display_id, d.width_pt, d.height_pt, d.scale, (d.x, d.y))


def ordered_displays(displays: list[DisplayGeometry], current: DisplayGeometry) -> list[DisplayGeometry]:
    """`current` first: the brain plans for the first display it is told about."""
    return [current] + [d for d in displays if d.display_id != current.display_id]


def find_frame(frames: list[Frame], seq: int | None) -> Frame | None:
    if seq is None:
        return frames[-1] if frames else None
    return next((f for f in frames if f.seq == seq), None)


class Session:
    def __init__(self, cfg: SessionConfig, sink: EventSink):
        self.cfg = cfg
        self.sink = sink
        self.clock = SessionClock()
        self.ring = FrameRing(FRAME_RING_SIZE)
        self.session_id: str | None = None
        self._serial = 0
        self._ws: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._frames: deque[Frame] = deque(maxlen=FRAME_BACKLOG)
        self._frame_ready = asyncio.Event()
        self._commands: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._call = PlannerCall()
        self._before: Step | None = None  # what ran right before this line. None after a wait
        self._acting = False
        self._posting = False  # a line is going out as real input right now
        # After a stop, lines are refused until the brain has taken the stop in
        # (it answers with a resting label) and nothing of ours is still running.
        self._halted = False
        self._halt_seen = False
        self._capturer: ScreenWatch | None = None
        self._requested = False  # a request is running, so the screen is being watched
        self._sent_at = 0.0  # when the newest picture the brain has was taken
        self._capture_failures = 0  # failed capture attempts in a row
        self._capture_retry: asyncio.TimerHandle | None = None
        self._display: DisplayGeometry | None = None
        self._capture_edge = CAPTURE_MAX_EDGE
        self._killswitch = KillSwitch()
        self._executor = Executor(
            make_input_backend(cfg.mode == protocol.MODE_DRIVE),
            self.clock,
            self._killswitch,
            live=cfg.mode == protocol.MODE_DRIVE,
        )
        self._monitor = UserInputMonitor(self._killswitch, self._user_input_from_hook, self._escape_from_hook)
        self._loan = PointerLoan()  # the user's mouse pointer goes back to them after each click
        self._return_when_idle = False  # the request ended while a line was still running
        self._pause = pause.Pause()
        self._pause_began = asyncio.Event()
        self._going_out = asyncio.Lock()
        self._held_since: float | None = None  # the user said something the planner has not read yet

    # ------------------------------------------------------------- sending
    async def _send(self, kind: str, data: dict[str, Any]) -> None:
        self._serial += 1
        await self._ws.send(protocol.encode(kind, self.session_id, self.clock.now(), self._serial, data))

    def _emit(self, kind: str, text: str = "", **data: Any) -> None:
        self.sink(UiEvent(kind, text, data))

    # ------------------------------------------------------------- lifecycle
    async def run(self) -> None:
        """Connect, serve the session until it ends, and say why it ended."""
        self._loop = asyncio.get_running_loop()
        reason = "The session ended."
        try:
            async with connect(self.cfg.url, max_size=MAX_MESSAGE_BYTES, proxy=None) as ws:
                self._ws = ws
                self._start_monitor()
                await self._handshake()
                self._start_capture()
                async with asyncio.TaskGroup() as group:
                    group.create_task(self._send_frames())
                    group.create_task(self._run_commands())
                    group.create_task(self._end_pauses())
                    await self._read()
                    raise _SessionOver
        except* _SessionOver:
            pass
        except* ConnectionClosed as exc:
            reason = f"The brain closed the session: {exc.exceptions[0].reason or 'no reason given'}"
        except* (OSError, TimeoutError, ValueError) as exc:
            reason = str(exc.exceptions[0]) or type(exc.exceptions[0]).__name__
        finally:
            self._shutdown()
            self._emit(events.CLOSED, reason)

    def _start_monitor(self) -> None:
        """Watch for Esc twice and for the user taking over. Act mode does not run without it."""
        self._monitor.start()
        if not self._monitor.error:
            return
        if self.cfg.mode == protocol.MODE_DRIVE:
            raise ValueError(f"Act mode is off because Esc twice could not be set up: {self._monitor.error}")
        self._emit(events.ERROR, f"Esc twice is not available: {self._monitor.error}", code="monitor")

    def _shutdown(self) -> None:
        if self._capture_retry is not None:
            self._capture_retry.cancel()
            self._capture_retry = None
        if self._capturer is not None:
            self._capturer.stop()
            self._capturer = None
        self._executor.release_all()
        self._loan.give_back()
        with contextlib.suppress(Exception):  # the hook thread may never have started
            self._monitor.stop()

    async def _handshake(self) -> None:
        displays = list_displays()
        if not displays:
            raise ValueError("No active display: the screen is asleep or locked.")
        self._display = chosen_display(self.cfg.display, displays)
        self._capture_edge = capture_edge(self._display, displays)
        nonce = protocol.new_nonce()
        create = protocol.session_create(
            client=CLIENT_NAME,
            mode=self.cfg.mode,
            displays=[display_info(d) for d in ordered_displays(displays, self._display)],
            owner_token=self.cfg.owner_token,
            nonce=nonce,
            drive_consent=self.cfg.drive_consent,
            confirmations=self.cfg.confirmations,
        )
        await self._send("session.create", create)
        async with asyncio.timeout(HANDSHAKE_TIMEOUT_S):
            first = protocol.decode(await self._ws.recv())
        if first.type != "session.created":
            raise ValueError("The brain did not open a session.")
        if not protocol.brain_proved_owner(self.cfg.owner_token, nonce, first.data.get("owner_proof")):
            raise ValueError(NOT_OUR_BRAIN)
        self.session_id = first.data.get("session")
        self._emit(events.CONNECTED, str(first.data.get("provider", "")), mode=self.cfg.mode)

    # ------------------------------------------------------------- frames
    def _start_capture(self) -> None:
        capturer = ScreenWatch(
            make_backend("auto"),
            self._display,
            self.clock,
            self.ring,
            fps=CAPTURE_FPS_ALL if self._display.display_id == WHOLE_DESKTOP_ID else CAPTURE_FPS,
            max_edge=self._capture_edge,
            jpeg_quality=CAPTURE_JPEG_QUALITY,
            on_frame=self._frame_from_capture_thread,
        )
        capturer.on_capture_lost = functools.partial(self._capture_lost_from_capture_thread, capturer)
        self._capturer = capturer.start()
        if self._requested:
            capturer.resume()

    def _frame_from_capture_thread(self, frame: Frame) -> None:
        self._loop.call_soon_threadsafe(self._queue_frame, frame)

    def _capture_lost_from_capture_thread(self, capturer: ScreenWatch) -> None:
        self._loop.call_soon_threadsafe(self._capture_lost, capturer)

    def _capture_lost(self, capturer: ScreenWatch) -> None:
        """Start capture again after it stopped.

        The capture loop ends for good after one failed grab, and a locked
        screen is enough to fail one. Without this the planner would keep
        seeing the last picture from before the screen locked."""
        if capturer is not self._capturer:
            return  # already replaced
        self._capture_failures += 1
        if self._capture_failures == 1:
            self._emit(events.ERROR, CAPTURE_STOPPED, code="capture", reason=str(capturer.last_error or ""))
        self._capture_retry = self._loop.call_later(capture_retry_delay(self._capture_failures), self._restart_capture)

    def _restart_capture(self) -> None:
        if self._capture_retry is not None:
            self._capture_retry.cancel()
            self._capture_retry = None
        if self._capturer is not None:
            self._capturer.stop()
        self._start_capture()

    def _queue_frame(self, frame: Frame) -> None:
        if self._capture_failures:
            self._capture_failures = 0
            self._emit(events.CAPTURE_BACK)
        self._frames.append(frame)
        self._frame_ready.set()

    async def _send_frames(self) -> None:
        while True:
            await self._frame_ready.wait()
            self._frame_ready.clear()
            while self._frames:
                frame = self._frames.popleft()
                await self._ws.send(
                    protocol.media(protocol.MEDIA_SCREEN_FRAME, self.clock.now(), frame.seq, frame.jpeg)
                )
                meta = {"seq": frame.seq, "width": frame.width, "height": frame.height, "captured": round(frame.t, 4)}
                if frame.display is not None:
                    meta["display"] = frame.display.display_id
                    meta["scale"] = frame.display.scale
                await self._send("media.frame.meta", meta)
                self._sent_at = frame.t

    async def _new_picture(self) -> bool:
        """Watch the screen for a request, starting with a picture taken now. False when none could be taken."""
        self._requested, asked = True, self.clock.now()
        if self._capturer is None:
            return True  # the session is ending
        self._capturer.resume()
        try:
            async with asyncio.timeout(PICTURE_WAIT_S):
                while self._sent_at < asked and not self._halted:
                    await asyncio.sleep(0.01)
        except TimeoutError:
            return False
        return True

    def follow_cursor(self) -> None:
        """Capture the display the pointer is on (called before a new request)."""
        if self.cfg.display != DISPLAY_UNDER_POINTER:
            return
        current = display_at(*cursor_position())
        if current is None or self._display is None or current.display_id == self._display.display_id:
            return
        self._display = current
        self._restart_capture()

    # ------------------------------------------------------------- reading
    async def _read(self) -> None:
        async for raw in self._ws:
            if isinstance(raw, bytes):
                continue  # voice out: not played by this client
            try:
                event = protocol.decode(raw)
            except ValueError:
                continue
            await self._handle(event)

    async def _handle(self, event: protocol.Envelope) -> None:
        d = event.data
        match event.type:
            case "computer.commands":
                if self._capturer is not None and self._requested:  # a late line does not start it watching again
                    self._capturer.resume()
                self._pause.lines_came()
                for cmd in d.get("cmds", []):
                    if isinstance(cmd, dict):
                        self._commands.put_nowait(cmd)
            case "computer.label.updated":
                label = str(d.get("label", ""))
                if label in RESTING_LABELS:
                    self._drop_pending()
                    self._halt_seen = self._halted
                    self._pause.lines_done()
                    self._resume_if_settled()
                if label != WORKING and self._capturer is not None:
                    self._capturer.look()
                self._emit(events.LABEL, label, detail=str(d.get("detail", "")))
            case "say":
                self._emit(events.SAY, str(d.get("text", "")))
            case "task.updated":
                self._emit(events.TASK, str(d.get("title", "")), state=d.get("state"), notes=d.get("notes") or [])
            case "confirm.request":
                self._emit(
                    events.CONFIRM,
                    str(d.get("summary", "")),
                    confirm_id=d.get("confirm_id"),
                    countdown_s=d.get("countdown_s", 0),
                )
            case "computer.safety.finished":
                if d.get("outcome") == "block":
                    self._emit(events.BLOCKED, str(d.get("reason") or "The safety check refused that step."))
            case "error":
                self._emit(events.ERROR, str(d.get("message", "")), code=d.get("code"))
            case _:
                pass  # clock reports, live events, drawing: not shown by this client

    # ------------------------------------------------------------- commands
    def _drop_pending(self) -> None:
        while not self._commands.empty():
            self._commands.get_nowait()
        if not self._acting:
            self._executor.release_all()

    async def _run_commands(self) -> None:
        while True:
            wire = await self._commands.get()
            self._acting = True
            try:
                result = await self._run_command(wire)
            finally:
                self._acting = False
                self._resume_if_settled()
                if self._return_when_idle:
                    await self.return_pointer()
            await self._send("computer.command.results", {"results": [result]})

    async def _run_command(self, wire: dict[str, Any]) -> dict[str, Any]:
        answer_by = self._loop.time() + pause.HOLD_S
        cmd_id, line = str(wire.get("cmd_id", "")), str(wire.get("line", ""))
        self._call.started(line)
        drive = self.cfg.mode == protocol.MODE_DRIVE and wire.get("mode", self.cfg.mode) == protocol.MODE_DRIVE
        via = VIA_INPUT if drive else VIA_DRY_RUN
        seq = wire.get("frame_seq", wire.get("seq"))
        frame = find_frame(self.ring.latest(FRAME_RING_SIZE), seq if isinstance(seq, int) else None)
        if self._halted:
            error = "stopped"
        elif self._holding() and not line.startswith("release"):
            error = HELD_BACK
        elif drive and self._user_first(line):
            error = await self._wait_for_user(answer_by) or pause.NOT_RUN
        elif drive and self._capture_failures and not line.startswith("release"):
            error = BLIND  # the planner would be working from an old picture
        else:
            path = pointer_path(line, frame)
            await self._point(path[:1], lead=drive)
            error = await self._post(frame, line) if drive else None
            await self._point(path[1:], lead=False)
            if self._pause.on:  # the user stepped in while it ran
                error = await self._wait_for_user(answer_by) or pause.CUT_SHORT
        self._emit(events.COMMAND, line, ok=error is None, error=error, dry_run=not drive)
        return protocol.command_result(cmd_id, self.clock.now(), error=error, via=via)

    async def _point(self, points: list[tuple[float, float]], *, lead: bool) -> None:
        """Tell the interface where the next step points, and let its pointer get there first."""
        for x, y in points:
            self._emit(events.POINTER, x=x, y=y)
        if points and lead:
            await asyncio.sleep(POINTER_LEAD_S)

    async def _post(self, frame: Frame | None, line: str) -> str | None:
        """Post one line as real input. Returns the error, or None when it ran."""
        if self._killswitch.stopped:
            return "stopped"
        if frame is None:
            return "no_frame_mapping"
        try:
            parsed = parse_line(line, width=frame.width, height=frame.height)
            if not isinstance(parsed, Command):
                return "bad_command"
        except Exception as exc:  # noqa: BLE001 - a line that does not parse
            return f"{type(exc).__name__}: {exc}"
        before = None if self._call.at_first_line else self._before  # what ended the last call has been looked at
        self._before = None if parsed.verb == "wait" else Step(parsed.verb, self.clock.now())
        if self._can_end_early(parsed):
            return None if await self._wait_for_screen(parsed.args["ms"], before) else "stopped"
        if parsed.verb == "type" and win32.typing_picks_an_icon():
            return NO_TEXT_FIELD
        if parsed.verb in BORROWING_VERBS:
            self._loan.take()
        self._posting = True
        try:
            result = await self._executor.execute(parsed, frame)
        except Exception as exc:  # noqa: BLE001 - a key this keyboard lacks, or Windows refusing input
            self._executor.release_all()
            return f"{type(exc).__name__}: {exc}"
        finally:
            slow = parsed.verb == "drag" or parsed.args.get("button", "left") != "left"
            try:
                await self._settle_pointer(parsed.verb, slow=slow)
            finally:
                self._posting = False
        return result.error

    async def _wait_for_screen(self, ms: int, before: Step | None) -> bool:
        def stopped() -> bool:
            return self._killswitch.stopped

        def is_last() -> bool:
            return self._call.at_last_line

        watch, clock = self._capturer, self.clock
        return await wait_for_screen(ms, watch, clock, stopped, self._holding, before=before, is_last=is_last)

    def _can_end_early(self, cmd: Command) -> bool:
        """A long wait for something on the screen. Never while a key or button is held: its length is the point."""
        held = self._executor.held
        if cmd.verb != "wait" or cmd.args["ms"] < LONG_WAIT_MS or self._capturer is None:
            return False
        return held.button is None and not held.keys

    async def _settle_pointer(self, verb: str, *, slow: bool = False) -> None:
        """After a line: the mouse pointer goes back to the user, unless the line needs it to stay."""
        if self._executor.held.button is not None or verb == "move":
            # A held button would drag, and a hover ends when the pointer goes.
            self._loan.leave(moved=verb in BORROWING_VERBS)
        elif verb in BORROWING_VERBS or (verb == "release" and self._loan.out):
            await asyncio.sleep(pointer_loan.SETTLE_SLOW_S if slow else pointer_loan.SETTLE_S)
            self._loan.give_back()

    # ------------------------------------------------------------- stopping
    def _escape_from_hook(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._stop_input, "escape", "Stopped: Esc twice.")

    def _user_input_from_hook(self, kind: str, _keycode: int | None, _at: float) -> None:
        if kind not in TAKEOVER_KINDS or self.cfg.mode != protocol.MODE_DRIVE or win32.meant_for_us(kind):
            return
        self._pause.used()
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._user_stepped_in)

    def _user_stepped_in(self) -> None:
        """A key press or click of the user's, somewhere else than on Freefall's own windows."""
        if self._halted or not self._pause.noted or not (self._requested or self._acting):
            return
        if self.cfg.resumes:
            self._pause_input()
        else:
            self._stop_input("user-input", TOOK_OVER)

    # ------------------------------------------------------------- pausing
    def _user_first(self, line: str) -> bool:
        """Whether a line has to wait because the user is using the computer, or was when it was planned."""
        if not self.cfg.resumes or line.startswith("release"):  # letting go of a key or button always runs
            return False
        return self._pause.on or self._pause.outdated or self._pause.recent()

    def _pause_input(self) -> None:
        """The user is using the computer: let go of everything and wait for them."""
        if self._halted or self._pause.on:
            return
        self._pause.begin()
        self._pause_began.set()
        self._killswitch.trigger("the user is using the computer")  # ends the line that is running
        self._executor.release_all()
        self._loan.give_back()
        self._emit(events.PAUSED, PAUSED_WHY)

    async def _wait_for_user(self, answer_by: float) -> str | None:
        """Hold a line until the user is done, or the brain is about to give up on the line.
        Returns "stopped" when the task was stopped meanwhile."""
        if self._pause.recent():
            self._pause_input()
        while self._pause.on and not self._halted and self._loop.time() < answer_by:
            await asyncio.sleep(pause.POLL_S)
        return "stopped" if self._halted else None

    async def _end_pauses(self) -> None:
        """End each pause once the user is done, whether or not a line is waiting for it."""
        while True:
            await self._pause_began.wait()
            self._pause_began.clear()
            while self._pause.on and not self._halted:
                # A line that was cut short has to be out of the way: it would read the new kill switch and carry on.
                if self._pause.quiet() and not self._posting and not win32.holds_input():
                    self._pause.end()
                    self._fresh_killswitch()
                    self._emit(events.RESUMED)
                elif self._pause.too_long():
                    self._stop_input("user-input", TOOK_OVER)
                else:
                    await asyncio.sleep(pause.POLL_S)

    def _stop_input(self, scope: str, why: str) -> None:
        self._killswitch.trigger(why)
        self._halted, self._halt_seen = True, False
        self._pause.clear()
        self._drop_pending()
        released = [str(e.key) for e in self._executor.release_all() if getattr(e, "key", None)]
        self._loan.give_back()
        asyncio.ensure_future(self._nack(scope, released))
        self._emit(events.STOPPED, why)

    async def _nack(self, scope: str, released: list[str]) -> None:
        with contextlib.suppress(ConnectionClosed):
            async with self._going_out:  # a stop never overtakes the request it is meant to stop
                await self._send("computer.input.nack", {"scope": scope, "cmd_ids": [], "released": released})

    def _resume_if_settled(self) -> None:
        if self._halted and self._halt_seen and not self._acting:
            self._rearm()

    def _rearm(self) -> None:
        """A kill switch stops for good, so accepting lines again takes a fresh
        one. Never while a line is still running: it would read the new switch
        and carry on."""
        self._halted = self._halt_seen = False
        self._fresh_killswitch()

    def _fresh_killswitch(self) -> None:
        self._killswitch = KillSwitch()
        self._executor.killswitch = self._killswitch
        self._monitor.killswitch = self._killswitch

    # ------------------------------------------------------------- requests
    async def prepare(self) -> bool:
        """Get ready for a new request from the user, whoever plans it. False when it cannot go ahead."""
        if self._halted and not self._acting:
            self._rearm()  # the earlier stop is over
        if self._pause.on and not self._acting:
            self._fresh_killswitch()  # the last request ended while it was paused
        self._held_since = self._before = None
        self._call = PlannerCall()
        self._pause.clear()  # the Enter or the shortcut that sent the request is not the user stepping in
        if self._capture_failures:
            self._restart_capture()  # do not wait out the retry delay with the user watching
        self.follow_cursor()
        if await self._new_picture():
            return True
        self._stop_input("escape", BLIND)
        self._emit(events.ERROR, BLIND, code="screen")
        return False

    async def submit(self, text: str) -> None:
        async with self._going_out:
            if await self.prepare():
                await self._send("input.text.append", {"text": text})

    async def confirm(self, confirm_id: str, approved: bool) -> None:
        await self._send("confirm.reply", {"confirm_id": confirm_id, "approved": approved})

    async def stop_task(self) -> None:
        self._stop_input("escape", "Stopped.")

    async def steps_announced(self, lines: Sequence[str]) -> None:
        """The planner's newest call has these lines. They come in one at a time, from the brain."""
        self._call.announce(lines)

    async def hold_steps(self, holding: bool) -> None:
        """Run no more steps until the planner has read what the user just said. A long wait ends at once."""
        self._held_since = self._loop.time() if holding else None

    def _holding(self) -> bool:
        """Its steps may be out of date. A planner that never reports reading it does not stay stuck."""
        return self._held_since is not None and self._loop.time() - self._held_since < HOLD_STEPS_S

    async def return_pointer(self) -> None:
        """The request is over: a pointer still left on a hover goes back to the user."""
        self._return_when_idle = self._acting  # a line is still running: when it is through
        self._requested = False
        if self._capturer is not None:
            self._capturer.rest()
        if not self._acting and self._executor.held.button is None:
            self._loan.give_back()

    async def audio(self, pcm: bytes) -> None:
        await self._ws.send(protocol.media(protocol.MEDIA_AUDIO_IN, self.clock.now(), 0, pcm))

    async def audio_end(self) -> None:
        await self._send("input.audio.end", {})

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()


class _SessionOver(Exception):
    """The reader finished: unwind the task group."""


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
