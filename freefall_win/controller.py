"""Ties the brain, the session, the planners, voice and the windows together."""

from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from . import api_keys, brainproc, events, protocol, settings, steering, voice
from .api_providers import API_PROVIDERS
from .at_once import answer, needs_no_model
from .claude_engine import LOOKING, ClaudeHost, ClaudeRun
from .claude_engine import SOURCE as SOURCE_CLAUDE
from .events import UiEvent
from .phone_control import PhoneControl
from .progress import LOOK, Progress, step_words
from .report import CONFIRMATIONS_QUESTION, DRIVE_QUESTION, key_question, log_line, outcome, recipient_question
from .session import HELD_BACK, SessionConfig, pointer_home
from .session_runner import SessionRunner
from .speech_control import AUDIO, HEARD, PAUSED, VOICE_ERROR, SpeechControl, transcript
from .system import desk
from .ui.agent_cursor import AgentCursor, step_tag
from .ui.hotkey import HOTKEY_ID, HotkeyFilter
from .ui.hud import Hud
from .ui.key_dialog import ask_key
from .ui.listening_pill import Pills
from .ui.prompt_bar import PromptBar
from .ui.screens import work_area
from .ui.settings_window import PERMISSIONS, PHONE, SettingsWindow
from .ui.tray import Tray
from .updater import Updater
from .words import ICON, MENU, SHORTCUT_KEYS, VARIABLE

log = logging.getLogger("freefall_win")

# Errors about this computer's own screen or keyboard hooks: shown, but they do not end a request.
LOCAL_ERRORS = frozenset({"monitor"})  # problems on this PC that do not end a request
CAPTURE_ERROR = "capture"
TRANSCRIBED = frozenset(
    {events.SAY, events.ENGINE, events.COMMAND, events.CONFIRM, events.BLOCKED, events.ERROR, events.STOPPED}
)
CLOSING_S = 1.0  # how long a microphone may take to close when Freefall ends
READY = "ready"  # internal event: the brain and session are up
RESTING = frozenset({"Listening", "Idle", "Paused"})
NO_BRAIN = "brain"  # error code: the brain did not start


def brain_spec(current: settings.Settings) -> brainproc.BrainSpec:
    """What to start the brain with. Raises BrainError when the planner needs an API key and there is none."""
    provider = API_PROVIDERS.get(current.planner)
    if provider is None:
        return brainproc.BrainSpec(current.brain_provider)
    key, _source = api_keys.look_up(provider.name)
    if not key:
        raise brainproc.BrainError(
            f"There is no key for {provider.title} yet. Add one in Freefall's settings. They are in the {MENU}."
        )
    return brainproc.BrainSpec(current.brain_provider, key_env=provider.key_env, key=key)


class Controller(SpeechControl, PhoneControl, QObject):
    incoming = Signal(int, object)  # (generation, UiEvent) from any thread
    listened = Signal(str, object)  # (AUDIO, sound) or (WORDS, text) from the always-listening threads

    phoned = Signal(str, object)  # what a phone asks for, from the threads of its server
    phone_link_changed = Signal(object)  # LinkState, from the thread that keeps the way for it open

    def __init__(self, app: QApplication) -> None:
        super().__init__()
        self.app = app
        self.settings = settings.load()
        self.prompt = PromptBar()
        self.hud = Hud()
        self.cursor = AgentCursor()
        self._pills = Pills()
        self.pill = self._pills.all[0]
        self.tray = Tray(len(QGuiApplication.screens()))
        self.window = SettingsWindow(len(QGuiApplication.screens()))
        self.recorder = voice.Recorder()
        self.listener = voice.Listener(lambda pcm: self.listened.emit(AUDIO, pcm))
        self._set_up_speech()
        self.updater = Updater(self._is_idle)
        self._brain: brainproc.BrainHandle | None = None
        self._runner: SessionRunner | None = None
        self._claude: ClaudeRun | None = None
        self._claude_plans = False  # the request that runs, or the last one
        self._claude_host = ClaudeHost()  # keeps Claude Code open between requests
        self._generation = 0
        self._ready = False
        self._down = ""  # why no request can go out, once starting has failed or the brain is gone
        self._speech_waits = False  # the speech model is loaded once the brain is up
        self._busy = False
        self._answer = ""
        self._problem = ""
        self._stopped = False
        self._paused = False  # the user is using the computer: the task waits for them
        self._seen_activity = False  # the brain reacted to the current request
        self._progress, self._request = Progress(), ""  # what the running request is doing, and its words
        self._step_failed = False  # the card says why the last step did not run
        self._outcome_waits = False  # a request ended while the user was talking: its answer is shown after that
        self._planned_only = False  # the current request's steps were planned in Watch mode, not run
        self._capture_problem = ""  # why the screen cannot be captured right now, if it cannot
        self._brain_resting = True
        self._lifecycle = threading.Lock()
        self._restarting = threading.Lock()  # one start-up at a time, so no brain is started twice or lost
        self._closing = False
        self._hotkey_key = 0
        self._first_request = ""
        self._hotkey_filter = HotkeyFilter(self._hotkey_pressed)
        self._set_up_phone()
        self._connect()

    def _connect(self) -> None:
        """Wire the windows, the tray and the worker threads to this object."""
        self.incoming.connect(self._on_event)
        self.listened.connect(self._on_listened)
        self.prompt.submitted.connect(self.submit)
        self.hud.comes.connect(self.prompt.close_bar)
        self.hud.comes.connect(self._pills.hide)
        self.prompt.planner_toggled.connect(self._toggle_planner)
        self.prompt.mode_toggled.connect(self._toggle_mode)
        self.hud.confirm_answered.connect(self._answer_confirm)
        self.tray.ask_requested.connect(self.open_prompt)
        self.tray.stop_requested.connect(self.stop)
        self.tray.restart_requested.connect(lambda: self._restart(new_brain=True))
        self.tray.quit_requested.connect(self.quit)
        self.tray.planner_chosen.connect(self._choose_planner)
        self.tray.settings_requested.connect(self.open_settings)
        self.tray.phone_requested.connect(lambda: self.open_settings(PHONE))
        self.tray.mode_chosen.connect(self._choose_mode)
        self.tray.display_chosen.connect(lambda n: self._apply(self.settings.with_(display=n)))
        self.tray.confirmations_chosen.connect(self._choose_confirmations)
        self.tray.listening_chosen.connect(lambda on: self._apply(self.settings.with_(listening=on)))
        self.tray.auto_update_chosen.connect(lambda on: self._apply(self.settings.with_(auto_update=on)))
        self.tray.update_requested.connect(self.updater.ask)
        self._connect_window()
        self.updater.said.connect(self._on_update_news)
        self.updater.offered.connect(self.tray.offer_update)
        self.updater.leaving.connect(self.quit)

    def _connect_window(self) -> None:
        """Wire the settings window. It asks for the same changes as the tray, and a few more."""
        planner, general = self.window.planner, self.window.general
        planner.chosen.connect(lambda name, model: self._apply(self.settings.planning_with(name, model)))
        planner.key_requested.connect(self._change_key)
        planner.key_removed.connect(self._forget_key)
        general.hotkey_chosen.connect(self._change_hotkey)
        general.mode_chosen.connect(self._choose_mode)
        general.display_chosen.connect(lambda n: self._apply(self.settings.with_(display=n)))
        general.confirmations_chosen.connect(self._choose_confirmations)
        general.listening_chosen.connect(lambda on: self._apply(self.settings.with_(listening=on)))
        general.wake_word_chosen.connect(lambda word: self._apply(self.settings.with_(wake_word=word)))
        general.auto_update_chosen.connect(lambda on: self._apply(self.settings.with_(auto_update=on)))
        general.transcript_chosen.connect(lambda on: self._apply(self.settings.with_(transcript=on)))
        general.update_requested.connect(self.updater.ask)
        self.window.pointer.chosen.connect(
            lambda shape, colour: self._apply(self.settings.with_(pointer=shape, pointer_colour=colour))
        )

    # ------------------------------------------------------------- start and stop
    def start(self, first_request: str = "") -> None:
        """Show the tray icon and start the brain. `first_request` is sent once the brain is up."""
        self._first_request = first_request.strip()
        self._show_settings()
        self.tray.show()
        self._register_hotkey()
        self._speech_waits = True
        self._set_listening()
        self._restart(new_brain=True)
        if self.settings.phone:
            self._set_phone()
        self.updater.start(self.settings.auto_update)
        if desk.not_allowed(self._acts()):  # on a Mac, the first time
            self.open_settings(PERMISSIONS)

    def quit(self) -> None:
        log.info("quit")
        self._closing = True
        self.updater.stop()
        self._generation += 1  # nothing from the old session is shown any more
        self._hotkey_timer.stop()
        desk.unregister_hotkey(HOTKEY_ID)
        self.recorder.stop()
        self._listener_check.stop()
        self._pill_timer.stop()
        self._pills.hide()
        self.window.hide()
        self.listener.stop()
        self.phone.close()
        with self._restarting:  # a start-up in flight finishes first, so its brain is stopped too
            self._shut_down(stop_brain=True)
        self.tray.hide()
        voice.wait_until_closed(CLOSING_S)
        self.app.quit()

    def _register_hotkey(self) -> None:
        try:
            modifiers, key = desk.parse_hotkey(self.settings.hotkey)
        except ValueError as exc:
            self._notice(f"The shortcut {self.settings.hotkey!r} is not valid: {exc}. Use the {ICON} instead.")
            return
        if not self._take_hotkey(modifiers, key):
            self._notice(
                f"Another program already uses {self.settings.hotkey.title()}. Click the {ICON} to ask Freefall, "
                "or pick another shortcut in its settings."
            )

    def _take_hotkey(self, modifiers: int, key: int) -> bool:
        """Listen for this shortcut. False when another program has it."""
        self.app.installNativeEventFilter(self._hotkey_filter)  # once is enough, and again does no harm
        if not desk.register_hotkey(HOTKEY_ID, modifiers, key):
            return False
        self._hotkey_key = key
        return True

    def _change_hotkey(self, typed: str) -> None:
        """Another shortcut, from now on. The old one stays when another program has the new one."""
        try:
            modifiers, key = desk.parse_hotkey(typed)
        except ValueError:
            problem = (
                f"Use Space, Enter, Tab, F1 to F4, a letter or a number, with {SHORTCUT_KEYS.replace(' and ', ' or ')}."
            )
        else:
            if desk.is_in_the_way(modifiers, key):
                self._show_settings()
                self.window.general.say_about_hotkey(
                    f"{typed.title()} is used for other things. Hold two of {SHORTCUT_KEYS}, or use Space."
                )
                return
            desk.unregister_hotkey(HOTKEY_ID)
            if self._take_hotkey(modifiers, key):
                self._apply(self.settings.with_(hotkey=typed))
                self.window.general.say_about_hotkey(f"{typed.title()} opens Freefall now. Hold it to talk.")
                return
            self._register_hotkey()
            problem = f"Another program already uses {typed.title()}."
        self._show_settings()
        self.window.general.say_about_hotkey(problem)

    def _shut_down(self, *, stop_brain: bool) -> None:
        with self._lifecycle:
            self._ready = False
            claude, self._claude = self._claude, None
            runner, self._runner = self._runner, None
            brain = self._brain
            if stop_brain:
                self._brain = None
        if claude is not None:
            claude.stop()
        if stop_brain:
            self._claude_host.discard()  # its tools were attached to that brain
        if runner is not None:
            runner.close()
        if stop_brain and brain is not None:
            brainproc.stop(brain)

    def _restart(self, *, new_brain: bool) -> None:
        """Start (or restart) the brain and the session on a worker thread."""
        self._generation += 1
        generation = self._generation
        current = self.settings
        self._down = ""
        self._drop_waiting()  # said for the session that is ending, in the mode it had
        self._call_off_talk()
        if self._busy:  # the task in progress ends with its session
            self._busy = False
            self.hud.hide()
            self.cursor.hide()

        def work() -> None:
            with self._restarting:
                if self._closing or generation != self._generation:
                    return  # a newer restart is waiting behind this one and does the work
                self._start_session(generation, current, new_brain)

        threading.Thread(target=work, name="freefall-start", daemon=True).start()

    def _start_session(self, generation: int, current: settings.Settings, new_brain: bool) -> None:
        """Replace the session (and the brain, when asked). Called with `_restarting` held."""
        self._shut_down(stop_brain=new_brain)
        brain = self._brain
        try:
            if brain is None:
                brain = brainproc.start(brain_spec(current), settings.log_dir())
        except brainproc.BrainError as exc:
            self.incoming.emit(generation, UiEvent(events.ERROR, str(exc), {"code": NO_BRAIN}))
            return
        acting = current.effective_mode == protocol.MODE_DRIVE
        cfg = SessionConfig(
            brain.url,
            brain.owner_token,
            current.effective_mode,
            acting,
            current.display,
            current.confirmations,
            resumes=current.planner == settings.PLANNER_CLAUDE,
        )
        runner = SessionRunner(cfg, lambda event: self.incoming.emit(generation, event)).start()
        with self._lifecycle:  # kept even if a newer restart is waiting: it shuts these down first
            self._brain, self._runner = brain, runner

    # ------------------------------------------------------------- settings
    def open_settings(self, page: str = "") -> None:
        """The settings window, on the page of the planner in use unless another is named. Never beside a running
        task: a planner that clicks and types must not find its own switches on the screen."""
        if self._busy:
            self._show_said("Settings open after this task.")
            return
        self.prompt.hide()
        self.window.show_settings(self.settings)
        self.window.open(page or self.settings.planner, self._screen_rect())

    def _show_settings(self) -> None:
        self.window.show_settings(self.settings)
        self.prompt.show_settings(self.settings)
        self.tray.show_settings(self.settings)
        self.cursor.wear(self.settings.pointer, self.settings.pointer_colour)

    def _apply(self, new: settings.Settings) -> None:
        old, self.settings = self.settings, new
        try:
            settings.save(new)
        except OSError as exc:
            self._notice(f"Settings could not be saved: {exc.strerror or exc}")
        self._show_settings()
        if new.listening != old.listening:
            self._set_listening()
        if new.phone != old.phone:
            self._set_phone()
        self.updater.set_automatic(new.auto_update)
        if new.brain_provider != old.brain_provider:
            self._restart(new_brain=True)
        elif (new.effective_mode, new.display, new.confirmations) != (
            old.effective_mode,
            old.display,
            old.confirmations,
        ):
            self._restart(new_brain=False)
        elif new.claude_model != old.claude_model:
            self._warm_claude()

    def _toggle_planner(self) -> None:
        """On to the next one that is set up: both subscriptions, and the services with a key saved in Freefall."""
        now = self.settings.planner
        saved = [name for name in API_PROVIDERS if name == now or api_keys.source(name) == api_keys.SAVED]
        ready = [*settings.PLANS, *saved]
        self._choose_planner(ready[(ready.index(now) + 1) % len(ready)])

    def _choose_planner(self, planner: str) -> None:
        if planner in API_PROVIDERS and not api_keys.source(planner):
            self._change_key(planner)
            if not api_keys.source(planner):
                self._show_settings()  # the menu ticks the planner that is still in use
                return
            self._apply(self.settings.with_(planner=planner))
            self.open_settings(planner)  # a new key: this is where its models are
            return
        self._apply(self.settings.with_(planner=planner))

    def _change_key(self, name: str) -> None:
        """Ask for the key of this service and keep it. An empty answer forgets the saved one."""
        if self._must_wait():
            return
        source = api_keys.source(name)
        typed = self._ask_key(name, source)
        if typed is None or (not typed.strip() and source != api_keys.SAVED):
            return
        if not typed.strip():
            self._forget_key(name)
            return
        try:
            api_keys.save(name, typed)
        except api_keys.KeyProblem as exc:
            self._notice(str(exc))
            return
        self._key_changed(name)

    def _forget_key(self, name: str) -> None:
        provider = API_PROVIDERS[name]
        try:
            api_keys.remove(name)
        except api_keys.KeyProblem as exc:
            self._notice(str(exc))
            return
        self._key_changed(name)
        left = f" It still uses the one in the {VARIABLE} {provider.key_env}." if api_keys.source(name) else ""
        self._notice(f"Freefall has forgotten the {provider.title} key.{left}", tone="done", label="Key removed")

    def _key_changed(self, name: str) -> None:
        self.window.planner.key_changed(name)
        self._show_settings()
        if self.settings.planner == name:
            self._restart(new_brain=True)

    def _toggle_mode(self) -> None:
        acting = self.settings.effective_mode == protocol.MODE_DRIVE
        self._choose_mode(protocol.MODE_DRY_RUN if acting else protocol.MODE_DRIVE)

    def _choose_mode(self, mode: str) -> None:
        if mode == protocol.MODE_DRIVE and not self.settings.drive_consent:
            if self._must_wait() or not self._ask("Turn on Act mode", DRIVE_QUESTION):
                self._show_settings()
                return
            self._apply(self.settings.with_(mode=mode, drive_consent=True))
            return
        self._apply(self.settings.with_(mode=mode))

    def _choose_confirmations(self, asking: bool) -> None:
        if not asking and (
            self._must_wait() or not self._ask("Stop asking before risky steps", CONFIRMATIONS_QUESTION)
        ):
            self._show_settings()
            return
        self._apply(self.settings.with_(confirmations=asking))

    def _must_wait(self) -> bool:
        """Whether a task is running. No question is put on the screen then: the planner could answer it."""
        if self._busy:
            self._show_said("Change that after this task.")
        return self._busy

    def _ask(self, title: str, question: str) -> bool:
        self.prompt.hide()
        box = QMessageBox(QMessageBox.Icon.Question, title, question)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setWindowIcon(self.tray.icon())
        return box.exec() == QMessageBox.StandardButton.Yes

    def _ask_key(self, name: str, source: str) -> str | None:
        """The key the user typed, shown as dots. None when they closed the question."""
        self.prompt.hide()
        return ask_key(f"{API_PROVIDERS[name].title} key", key_question(name, source))

    # ------------------------------------------------------------- updates
    def _is_idle(self) -> bool:
        """Nothing is running, being said, asked or read, so Freefall can close and start again without being missed.
        A spoken conversation counts as going on until "goodbye", however quiet it is."""
        speaking = self._talking or self._awake or self._overheard_busy or bool(self._overheard_next)
        speaking = speaking or self._phone_talking or bool(self._phone_said)
        about_to = bool(self._spoken_due) or self._hotkey_timer.isActive()
        windows = (self.prompt, self.hud, self.window, self.tray.menu)
        showing = any(window.isVisible() for window in windows)
        asking = QApplication.activeModalWidget() is not None
        return not (self._busy or speaking or about_to or showing or asking)

    def _on_update_news(self, label: str, text: str, tone: str) -> None:
        if self._busy or self._talking or self.hud.asking:
            self._show_said(text)  # one line under what is going on
        else:
            self._notice(text, tone=tone, label=label)

    # ------------------------------------------------------------- requests
    def _screen_rect(self) -> QRect:
        return work_area(self.settings.display)

    def open_prompt(self) -> None:
        if self._busy:
            return
        self._drop_waiting()  # the user is about to ask for something else
        self.hud.hide()
        self._pills.hide()
        self.prompt.open(self._screen_rect())

    def submit(self, text: str) -> None:
        text = text.strip()
        if not text or self._busy:
            return
        if self._down:
            self._notice(self._down)
            return
        if QApplication.activeModalWidget() is not None:  # asked aloud: the planner could click "Yes" for the user
            self._notice("Answer the question on the screen first. Then ask again.", tone="wait", label="Waiting")
            return
        if problem := desk.not_allowed(self._acts()):
            self._notice(problem, tone="wait", label="Not allowed yet")
            self.open_settings(PERMISSIONS)
            return
        planner = self.settings.planner
        if planner not in self.settings.accepted_planners:
            if not self._ask("Before the first request", recipient_question(planner)):
                self.hud.hide()  # a spoken request may have left "Transcribing" up
                return
            self._apply(self.settings.with_(accepted_planners=(*self.settings.accepted_planners, planner)))
            if self._busy:  # another request got in while the question was up
                return
        with self._lifecycle:
            runner, brain = self._runner, self._brain
        if not self._ready or runner is None or brain is None:
            self._notice("Freefall is still starting. Try again in a moment.", tone="wait", label="Starting")
            return
        self._busy, self._answer, self._problem, self._stopped = True, "", "", False
        self._seen_activity = self._planned_only = self._paused = self._outcome_waits = False
        if self.settings.transcript:
            transcript.info("request %s", text)
        self.window.hide()  # nothing the planner clicks or types may land in the settings
        self.hud.set_screen(self._screen_rect())
        self.hud.clear()
        self.hud.show_busy("Thinking")
        self.hud.show_step(text)
        self._progress, self._request, self._step_failed = Progress(), text, False
        self._show_cursor()
        one_display = self.settings.display != settings.DISPLAY_ALL
        self._claude_plans = planner == settings.PLANNER_CLAUDE and not needs_no_model(text, one_display=one_display)
        if self._claude_plans:
            runner.prepare()
            generation = self._generation
            self._claude = ClaudeRun(
                text,
                brain.port,
                settings.data_dir() / "claude",
                lambda event: self.incoming.emit(generation, event),
                self.settings.claude_model,
                self._claude_host,
                self.settings.effective_mode,
            ).start()
        else:
            runner.submit(text)

    def _acts(self) -> bool:
        """Whether requests really use the mouse and keyboard."""
        return self.settings.effective_mode == protocol.MODE_DRIVE

    def _show_cursor(self) -> None:
        """Freefall's own pointer is on screen for the whole request."""
        self.cursor.say("Thinking")
        self.cursor.point_at(*pointer_home(self.settings.display))

    def stop(self) -> None:
        self._drop_waiting()
        self._call_off_talk()
        claude, runner = self._claude, self._runner
        if runner is not None:
            runner.stop_task()  # first: ending Claude Code can take seconds, and typing would go on meanwhile
        if claude is not None and claude.running:
            claude.stop()

    def _answer_confirm(self, confirm_id: str, approved: bool) -> None:
        if self._runner is not None:
            self._runner.confirm(confirm_id, approved)
        if self._busy:
            self.hud.show_busy("Working" if approved else "Thinking")
        self._next_from_phone()

    def _notice(self, text: str, *, tone: str = "error", label: str = "Problem") -> None:
        if self.prompt.isVisible():  # the user is typing: leave them the bar, and say it there
            self.prompt.show_note(text)
            self.hud.say_result(label, text, tone)
            return
        self.hud.set_screen(self._screen_rect())
        self.hud.clear()
        self.hud.show_result(label, text, tone)

    def _finish(self) -> None:
        self._busy = False
        self.cursor.retire()
        if self._runner is not None:
            self._runner.return_pointer()  # a pointer left on a hover goes back to the user
        self._outcome_waits = self._talking  # the card says "Listening": it stays up while they talk
        if not self._outcome_waits:
            self._show_outcome()
        self._next_in_line()
        self._load_speech()

    def _load_speech(self) -> None:
        """Once, when the brain is up: loading beside it made both take four seconds longer. Not during a task: the
        user's mouse passes through Freefall then, and loading holds up everything in here."""
        if self._speech_waits and self._ready and not self._busy:
            self._speech_waits = False
            voice.warm(self.settings.speech_model)
            self._speech_used()

    def _show_outcome(self) -> None:
        self._outcome_waits = False
        result = outcome(self._answer, self._problem or self._capture_problem, self._stopped, self._planned_only)
        self.hud.show_result(result.label, result.text, result.tone)

    # ------------------------------------------------------------- events
    def _on_event(self, generation: int, event: UiEvent) -> None:
        if generation != self._generation:
            return
        if event.kind != events.POINTER:
            log.info("%s", log_line(event))
        if self.settings.transcript and event.kind in TRANSCRIBED:
            transcript.info("%s %s", event.kind, event.text)
        claude_active = self._claude is not None and self._claude.running
        from_claude = event.data.get("source") == SOURCE_CLAUDE
        match event.kind:
            case events.CONNECTED:
                self._ready, self._down, self._capture_problem = True, "", ""
                self._warm_claude()
                request, self._first_request = self._first_request, ""
                if request:
                    self.submit(request)
                self._load_speech()
            case events.CLOSED:
                self._ready = False
                self._down = f"Freefall is disconnected. {event.text} Use Restart in the {MENU}."
                self._problem = self._problem or self._down
                self._finish()
            case events.LABEL:
                self._on_label(event.text, from_claude, claude_active)
            case events.SAY:
                self._answer = event.text
            case events.TASK:
                self._seen_activity = True
                notes = event.data.get("notes") or []
                if event.data.get("state") == "done" and not self._answer and isinstance(notes, list) and notes:
                    self._answer = answer(str(notes[-1]))
            case events.COMMAND:
                self._on_command(event)
            case events.ENGINE:
                if self._busy:
                    self._on_engine(event)
            case events.TAKEN_IN:
                self._meanwhile.was_read(event.data["number"])
                if not self._meanwhile.unread and self._runner is not None:
                    self._runner.hold_steps(False)
            case events.DECIDED:
                self._show_said(self._meanwhile.decide(steering.Decision(event.text, event.data["number"])))
            case events.CONFIRM:
                self.hud.show_confirm(str(event.data.get("confirm_id")), event.text, event.data.get("countdown_s", 0))
            case events.BLOCKED:
                self._problem = event.text
            case events.ERROR if event.data.get("code") == CAPTURE_ERROR:
                self._capture_problem = event.text  # the session keeps retrying: only a request needs to hear of it
            case events.CAPTURE_BACK:
                self._capture_problem = ""
            case events.POINTER:
                if self._busy:
                    self.cursor.point_at(float(event.data["x"]), float(event.data["y"]))
            case events.ERROR if event.data.get("code") == VOICE_ERROR:
                self._back_from_talking("" if self._was_called_off(event) else event.text)
            case events.ERROR:
                self._problem = event.text
                if event.data.get("code") == NO_BRAIN:
                    self._down = event.text
                if not self._busy:
                    self._notice(event.text)
                elif event.data.get("code") in LOCAL_ERRORS:
                    pass  # shown when the request ends
                elif self._brain_resting and not claude_active:
                    self._finish()  # refused before any work started: no resting label will follow
                else:
                    self._seen_activity = True
            case events.PAUSED | events.RESUMED:
                self._show_paused(event.kind == events.PAUSED, event.text)
            case events.STOPPED:
                if not self._stopped:  # the first one says why; ending Claude Code only adds "Stopped."
                    self._stopped, self._problem = True, event.text
                    self._drop_waiting()  # what is said after the stop is a new request
                    self._call_off_talk()
                self._paused = False
                if claude_active:
                    self._claude.stop()
            case _ if event.kind == HEARD:
                if self._was_called_off(event):
                    self._back_from_talking()
                else:
                    self._on_talked(event.text)
        self._next_from_phone()  # a sentence before it is through, or a question that was in its way is gone

    def _show_paused(self, paused: bool, why: str) -> None:
        self._paused = paused and self._busy
        # A question stays up while the user does something else, and so does "Listening" while they talk.
        if not self._busy or self.hud.asking or self._talking:
            return
        self.hud.show_busy(PAUSED if paused else "Working")
        self.cursor.say(PAUSED if paused else "Looking")
        self.hud.show_step(why if paused else self._request)

    def _warm_claude(self) -> None:
        """Start Claude Code ahead of the first request, once the user has agreed to that planner."""
        current, brain = self.settings, self._brain
        if (
            brain is None
            or current.planner != settings.PLANNER_CLAUDE
            or current.planner not in current.accepted_planners
        ):
            return
        self._claude_host.warm(brain.port, settings.data_dir() / "claude", current.claude_model)

    def _on_label(self, label: str, from_claude: bool, claude_active: bool) -> None:
        resting = label in RESTING
        if not from_claude:
            self._brain_resting = resting
        if not self._busy:
            return
        if not resting:
            self._seen_activity = True
            if label != "Waiting for you" and (self.hud.asking or not self._talking):
                self.hud.show_busy(PAUSED if self._paused else label)
            return
        if from_claude:
            self._finish()
            return
        # With Claude Code planning, the brain rests between Claude's steps: only
        # Claude Code's own end finishes the task. With the brain's own planner,
        # a resting label ends the task once the brain has reacted to it; one
        # that was already on its way when the request went out does not.
        if not claude_active and not self._claude_plans and self._seen_activity:
            self._finish()

    def _on_engine(self, event: UiEvent) -> None:
        """What Claude Code is about to do, or something it says on the way."""
        lines = event.data.get("lines")
        if lines:
            if self._runner is not None:
                self._runner.steps_announced(lines)
            self._progress.announce(lines)
        elif event.text == LOOKING:
            self._progress.look()
        elif not self._paused:
            self.hud.show_step(event.text)
            return
        self._show_doing()

    def _show_doing(self) -> None:
        if self._paused:  # nothing runs now, and the card says why
            return
        now = self._progress.now
        planning = self.settings.effective_mode != protocol.MODE_DRIVE and now != LOOK
        self.hud.show_action("Planning" if planning else step_words(now), self._progress.steps)
        tag = "Looking" if now == LOOK else step_tag(now)
        if tag:
            self.cursor.say(tag)

    def _on_command(self, event: UiEvent) -> None:
        if not self._busy:
            return
        error, planned = event.data.get("error"), bool(event.data.get("dry_run"))
        self._planned_only = self._planned_only or planned
        self._progress.ran(event.text, ok=error is None)
        self._show_doing()
        if error == HELD_BACK or self._paused:
            return  # the card shows what the user said, or that it waits for them
        if error is not None:
            self.hud.show_step(f"not run: {event.text} ({error})")
        elif planned:
            self.hud.show_step(f"plan: {event.text}")
        elif self._step_failed:
            self.hud.show_step(self._request)
        self._step_failed = error is not None
