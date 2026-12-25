"""What the user says, by holding the shortcut or while always listening, and what becomes of it.

One half of the Controller: it shares the controller's windows, settings and
state, and runs on the interface thread like it.
"""

from __future__ import annotations

import itertools
import logging
import time
from collections import deque

from PySide6.QtCore import QTimer
from PySide6.QtGui import QGuiApplication

from . import events, steering, voice
from .events import UiEvent
from .system import desk
from .ui.hud import PAUSED, TRANSCRIBING
from .ui.listening_pill import AWAKE, HEARING, IDLE

log = logging.getLogger("freefall_win")
# The words themselves. Only written when the user turned "transcript" on; never into app.log.
transcript = logging.getLogger("freefall_win.transcript")
transcript.propagate = False
transcript.setLevel(logging.INFO)

VOICE_ERROR = "voice"
HOTKEY_POLL_MS = 25
READY_AFTER_S = 0.10  # held this long, the microphone opens: later than most taps, sooner than the first word
TALK_AFTER_S = 0.30  # holding the shortcut this long starts push to talk
MEANT_TO_TALK_S = 0.8  # held this long, somebody said something: if nothing was recorded, they are told
SURELY_TALKED_S = 2.0  # and this long, a microphone that gave no sound at all is not just slow
MOST_HELD_A_POLL_S = 3 * HOTKEY_POLL_MS / 1000  # after standing still, nobody knows how long the key was down
HEARD = "heard"  # internal event: speech became text
AUDIO = "audio"  # always listening: something was said
WORDS = "words"  # always listening: what it was, as text
NEAR_MISS = 0.5  # how close to the wake word something ignored must be to be noted in the log
PILL_SYNC_MS = 300  # how often the listening pill is brought in line with what is going on
NEXT_AFTER_S = 2.5  # what was said during a request starts this long after it ends: time to read the answer
OVERHEARD_WAITING = 4  # things said that wait to become text; more than this and the oldest is dropped
LISTENER_CHECK_MS = 5000  # how often an open microphone is checked for having gone silent for good


class SpeechControl:
    def _set_up_speech(self) -> None:
        self._talks = itertools.count(1)
        self._hearing: set[int] = set()  # what becomes text now and is still wanted
        self._transcribing: int | None = None  # the session something said with the shortcut held was meant for
        self._overheard_busy = False  # something overheard is being transcribed
        self._overheard_s = 0.0  # and how long it was
        self._overheard_next: deque[bytes] = deque(maxlen=OVERHEARD_WAITING)  # what was said meanwhile
        self._awake = False  # the wake word was said: what is said needs none, until "goodbye"
        self._meanwhile = steering.Meanwhile()  # said while a request was running, and what waits to go next
        self._spoken_due = ""  # the next one, in the moment between the last one ending and it starting
        self._held_s = 0.0  # how long the shortcut has been down, as far as anyone looked
        self._held_seen_at = 0.0
        self._shows_listening = False  # for this hold: only once the microphone hears
        self._hotkey_timer = self._timer(HOTKEY_POLL_MS, self._poll_hotkey)
        self._pill_timer = self._timer(PILL_SYNC_MS, self._sync_pill)
        self._listener_check = self._timer(LISTENER_CHECK_MS, self._check_listener)
        self._rest_timer = self._timer(desk.SPEECH_RESTS_AFTER_S * 1000, self._rest_speech)
        self._rest_timer.setSingleShot(True)

    def _timer(self, every_ms: int, do) -> QTimer:
        timer = QTimer(self)
        timer.setInterval(every_ms)
        timer.timeout.connect(do)
        return timer

    # ------------------------------------------------------------- the speech model's memory
    def _speech_used(self) -> None:
        """Somebody speaks, or just did: the model stays for a while."""
        if desk.SPEECH_RESTS_AFTER_S:
            self._rest_timer.start()

    def _rest_speech(self) -> None:
        if self.settings.listening or self._talking or self._phone_talking:
            self._speech_used()
        else:
            voice.rest()

    # ------------------------------------------------------------- shortcut
    def _hotkey_pressed(self) -> None:
        self._held_s, self._held_seen_at = 0.0, time.monotonic()
        self._hotkey_timer.start()

    def _poll_hotkey(self) -> None:
        held = desk.key_is_down(self._hotkey_key)
        if held:
            now = time.monotonic()
            self._held_s += min(now - self._held_seen_at, MOST_HELD_A_POLL_S)
            self._held_seen_at = now
        if held and not self.recorder.recording and self._may_talk():
            if self._held_s >= TALK_AFTER_S:
                self._start_talking()
            elif self._held_s >= READY_AFTER_S and not voice.speech_problem(self.settings.speech_model):
                self.recorder.get_ready()
            return
        if held:
            if self.recorder.recording:
                self._show_talking()
            return
        self._hotkey_timer.stop()
        if self.recorder.recording:
            self._finish_talking()
            return
        self.recorder.forget()
        if self.hud.asking and self._held_s >= TALK_AFTER_S:
            log.info("shortcut: held while a question is up, ignored")  # they meant to talk, not to stop
        elif self._busy:
            log.info("shortcut: tap, stops the task")
            self.stop()
        elif self.prompt.isVisible():
            log.info("shortcut: tap, closes the bar")
            self.prompt.close_bar()
        else:
            log.info("shortcut: tap, opens the bar")
            self.open_prompt()

    def _may_talk(self) -> bool:
        """Holding the shortcut talks. While a task runs too, when its planner can take something in; else it
        stops. Not while a question is up: "Listening" would take its place on the card."""
        if not self._busy:
            return True
        if self.hud.asking:
            return False
        listens = self._claude is not None and self._claude.running
        return listens and not voice.speech_problem(self.settings.speech_model)

    def _start_talking(self) -> None:
        if problem := voice.speech_problem(self.settings.speech_model):
            self._cannot_talk(problem)
            return
        self.recorder.start()
        self._shows_listening = False
        log.info("shortcut: held, talking")
        voice.wake(self.settings.speech_model)  # while they speak, it is there again
        self._speech_used()
        self.listener.pause(True)  # push to talk has the microphone: do not hear it twice
        self.prompt.close_bar()
        self._show_talking()

    def _show_talking(self) -> None:
        """ "Listening" comes up once the microphone hears, so that nobody talks before it does."""
        if self.recorder.problem:
            self._cannot_talk(self.recorder.problem)
        elif self._shows_listening:
            self.hud.show_level(self.recorder.level())
        elif self.recorder.hears:
            self._shows_listening = True
            log.info("microphone: first sound after %.2f s", self.recorder.first_sound_s)
            self.hud.set_screen(self._screen_rect())
            self.hud.show_listening()

    def _cannot_talk(self, problem: str) -> None:
        log.info("shortcut: held, but nobody can talk: %s", problem)
        self._hotkey_timer.stop()
        self.recorder.forget()
        self.listener.pause(self._phone_talking)
        self._back_from_talking(problem)

    def _finish_talking(self) -> None:
        pcm = self.recorder.stop()
        log.info("shortcut: let go after talking, %.1f s of sound", voice.seconds(pcm))
        self.listener.pause(self._phone_talking)
        if voice.long_enough(pcm):
            self._to_text(pcm)
            return
        self._back_from_talking(self._nothing_recorded(pcm))
        self._next_from_phone()

    def _nothing_recorded(self, pcm: bytes) -> str:
        """What to tell somebody who talked and was not heard. Nothing after a short press."""
        if self._held_s < MEANT_TO_TALK_S:
            return ""
        if not pcm and self._held_s >= SURELY_TALKED_S:
            return "No sound comes from the microphone. Check which one is chosen in the sound settings."
        return "The microphone was not ready yet. Hold the shortcut again and talk when Freefall shows it listens."

    def _to_text(self, pcm: bytes) -> int:
        """What was said with the shortcut or the phone's button held. `_on_talked` gets the words, unless the number
        this returns is taken out of `_hearing` before."""
        self._speech_used()
        generation = self._transcribing = self._generation
        talk = next(self._talks)
        self._hearing.add(talk)
        self._show_busy(TRANSCRIBING)
        voice.transcribe_in_background(
            self.settings.speech_model,
            pcm,
            lambda text: self.incoming.emit(generation, UiEvent(HEARD, text, {"talk": talk})),
            lambda why: self.incoming.emit(generation, UiEvent(events.ERROR, why, {"code": VOICE_ERROR, "talk": talk})),
        )
        return talk

    def _call_off_talk(self) -> None:
        """The task was stopped: what was said before that, and isn't text yet, must not start another one."""
        self._hearing.clear()
        self._phone_said.clear()

    def _was_called_off(self, event: UiEvent) -> bool:
        talk = event.data.get("talk")
        wanted = talk is None or talk in self._hearing
        self._hearing.discard(talk)
        return not wanted

    @property
    def _talking(self) -> bool:
        """The user is talking into the shortcut, or what they said is still becoming text."""
        return self.recorder.recording or self._transcribing == self._generation

    def _show_busy(self, label: str = "") -> None:
        """What is going on, on the card, but never over a question: that would answer it for the user."""
        if not self.hud.asking:
            self.hud.show_busy(label or (PAUSED if self._paused else "Working"))

    def _on_talked(self, text: str) -> None:
        """What was said with the shortcut held. The task it was meant for may have ended meanwhile."""
        self._transcribing = None
        wake = self.settings.effective_wake_word
        named = voice.addressed(text, wake) if wake else None  # "Freefall, stop" is "stop"
        said = text.strip() if named is None else named
        goodbye = bool(wake) and voice.is_goodbye(said, wake, by_name=named is not None)
        if goodbye and (self._busy or self._awake or self._spoken_due):
            self._sleep()
        elif not said:
            self._back_from_talking()
            return
        elif not voice.is_stop(said):
            if self._busy:
                self._show_busy()  # in place of "Transcribing"
            self._ask_or_tell(said)
            return
        self._drop_waiting()
        self._back_from_talking()
        if self._busy:
            self.stop()

    def _back_from_talking(self, problem: str = "") -> None:
        """Nothing came of the talking. The card shows what it would show by now, and what waits goes on."""
        self._transcribing = None
        if self._busy:
            self._show_busy()
            self._show_said(problem)
        elif self._outcome_waits:
            self._show_outcome()
        elif problem:
            self._notice(problem)
        else:
            self.hud.hide()
        self._start_due_later()

    # ------------------------------------------------------------- always listening
    def _set_listening(self) -> None:
        """Open or close the microphone to match the setting."""
        # A transcription still running reports to nobody now; it must not leave listening stuck as busy.
        self._overheard_busy = False
        self._overheard_next.clear()
        self._awake = False
        self._listener_check.stop()
        self._pill_timer.stop()
        self._pills.hide()
        if not self.settings.listening:
            self._drop_waiting()  # switched off. A microphone that is only opened again leaves the queue alone
            if self.listener.listening:
                log.info("always listening: off")
            self.listener.stop()
            return
        problem = voice.speech_problem(self.settings.speech_model)
        try:
            if problem:
                raise voice.VoiceError(problem)
            self.listener.start()
        except voice.VoiceError as exc:
            # Leave the switch off: a tick next to a microphone that is not open would be a lie.
            self.settings = self.settings.with_(listening=False)
            self._show_settings()
            self._notice(f"Always listening is off. {exc}")
            return
        log.info("always listening: on")
        self._listener_check.start()
        self._pill_timer.start()
        self._sync_pill()

    def _sync_pill(self) -> None:
        """Show the listening pill whenever the microphone is open and nothing else of ours is on screen."""
        idle = not self._busy and not self.prompt.isVisible() and not self.hud.isVisible()
        if not (self.settings.listening and self.listener.listening and idle):
            self._pills.hide()
            return
        if self._overheard_busy:
            state = HEARING
        elif self._awake:
            state = AWAKE
        else:
            state = IDLE
        self._pills.show(QGuiApplication.screens(), state, self.settings.effective_wake_word)

    def _check_listener(self) -> None:
        """Open the microphone again if it stopped delivering sound (unplugged, or lost over a sleep)."""
        loudest = self.listener.take_loudest()
        if self.settings.transcript and loudest > voice.QUIET_LEVEL:
            # With the transcript on, to tell "the microphone hears nothing" from "the wake word was not made out".
            transcript.info("microphone: loudest sound %d (speech starts above %d)", loudest, voice.QUIET_LEVEL)
        if self.listener.stalled and not self._closing:
            log.info("always listening: the microphone went quiet for good; opening it again")
            awake = self._awake
            self.listener.stop()
            self._set_listening()
            self._awake = awake and self.listener.listening  # the same conversation, on a microphone that works

    def _on_listened(self, what: str, payload: object) -> None:
        """Something was said (AUDIO), or it has become text (WORDS). One is transcribed at a time."""
        if what == WORDS:
            self._overheard_busy = False
        if not self.settings.listening or self._closing:
            return
        if what == AUDIO:
            if self._overheard_busy:
                self._overheard_next.append(payload)  # a cough after "stop" must not take its place
            else:
                self._transcribe_overheard(payload)
            return
        self._on_overheard(str(payload))
        if self._overheard_next and not self._overheard_busy:
            self._transcribe_overheard(self._overheard_next.popleft())

    def _transcribe_overheard(self, pcm: bytes) -> None:
        self._overheard_busy = True
        self._overheard_s = len(pcm) / voice.BYTES_PER_SAMPLE / voice.RATE_HZ
        voice.expect(self.settings.effective_wake_word)
        voice.transcribe_in_background(
            self.settings.speech_model,
            pcm,
            lambda text: self.listened.emit(WORDS, text),
            lambda _why: self.listened.emit(WORDS, ""),  # noise, or nothing made out: not worth a card
        )

    def _on_overheard(self, text: str) -> None:
        """Act on what was said if it was said to Freefall. Anything else is dropped here, unlogged.

        The wake word starts a conversation: from then on everything said is a
        request, with no wake word, until "goodbye" or "turn off". "Stop" only
        stops what is running."""
        wake = self.settings.effective_wake_word
        named = voice.addressed(text, wake)  # None: not said to Freefall by name. "": its name alone
        said = named if named is not None else voice.addressed(text, "")
        if self.settings.transcript:
            # How far each thing said got, in numbers. Its words are written only if it turns out to be a request.
            closeness = voice.wake_closeness(text, wake)
            transcript.info("overheard %.1f s, %d chars, wake word match %.2f", self._overheard_s, len(text), closeness)
        if said is None:
            return  # noise: no words in it
        by_name = bool(wake) and named is not None
        is_stop = bool(said) and voice.is_stop(said)
        if wake and said and voice.is_goodbye(said, wake, by_name=by_name) and (by_name or self._awake or self._busy):
            # "Freefall, goodbye", "turn off": the end of the conversation and of whatever is running.
            self._sleep()
            if self._busy:
                self.stop()
            return
        if by_name and not self._awake and self.settings.planner in self.settings.accepted_planners:
            self._awake = True
            log.info("always listening: awake until goodbye")
        if self._busy:
            self._overheard_while_busy(said, by_name, is_stop)
            return
        if wake and not by_name and not self._awake:
            self._not_for_freefall(text)
            return
        if self.recorder.recording:
            return
        if is_stop:
            self._drop_waiting()  # nothing is running, but a request may be about to
            return
        if not by_name and not voice.worth_a_request(said):
            return  # a cough the speech model wrote down as "you" or "thank you"
        if self.settings.planner not in self.settings.accepted_planners:
            # The first request to a planner asks where the screen may go. That question is for a typed request.
            self._notice(
                "Type your first request: Freefall has a question to ask before it starts.",
                tone="wait",
                label="Heard you",
            )
            return
        if not said:  # only the wake word: the pill shows that everything said now is for Freefall
            if self.hud.isVisible():
                self.hud.hide()
            self._sync_pill()
            return
        self._ask_or_tell(said)

    # ------------------------------------------------------------- requests, and what waits
    def _ask_or_tell(self, said: str) -> None:
        """Something to do. A request of its own, or for the task that is running."""
        self._submit_due(self._generation)  # about to start: what was said may be about that one
        if self._busy:
            self._said_meanwhile(said)
        else:
            self._submit_spoken(said)

    def _next_in_line(self) -> None:
        """A request is over: the one that waited longest goes next, once the answer can have been read."""
        if not self._ready:
            self._drop_waiting()
            return
        self._meanwhile.request_over()
        self._spoken_due = self._meanwhile.take()  # "stop" and "goodbye" can still call it off
        self._start_due_later()

    def _start_due_later(self) -> None:
        if not self._spoken_due:
            return
        generation = self._generation

        def start() -> None:
            if not self._talking:  # else what they are saying comes first: it may call this one off
                self._submit_due(generation)

        QTimer.singleShot(int(NEXT_AFTER_S * 1000), start)

    def _drop_waiting(self) -> None:
        """Forget what was said to go next, also when the request before it has just ended."""
        self._meanwhile.clear()
        self._spoken_due = ""

    def _submit_due(self, generation: int) -> None:
        """The request before it has been over for a moment: send what waited, unless it was called off."""
        due, self._spoken_due = self._spoken_due, ""
        if due:
            self._submit_spoken(due, generation)

    def _submit_spoken(self, request: str, generation: int | None = None) -> None:
        """Send a spoken request. `generation`: the session it was said to, when it waited for a request to end."""
        if self._busy or self._closing:
            return  # something newer is already running
        if generation is not None and generation != self._generation:
            return  # said to a session that is gone, perhaps in another mode
        self.prompt.close_bar()
        log.info("voice request (%d chars)", len(request))  # that one was spoken, not what was said
        self.submit(request)

    def _overheard_while_busy(self, said: str, by_name: bool, is_stop: bool) -> None:
        """A request is running. "Stop" stops it; anything else said to Freefall changes it or goes next."""
        if is_stop:
            self._drop_waiting()
            self.stop()
        elif said and (by_name or (self._awake and voice.worth_a_request(said))):
            self._said_meanwhile(said)

    def _said_meanwhile(self, said: str) -> None:
        """Claude Code decides whether this changes the running request or waits its turn. The ChatGPT
        planner takes nothing in while it works, so there it waits."""
        number, claude = self._meanwhile.new_number(), self._claude
        if self.settings.transcript:
            transcript.info("said meanwhile (%d) %s", number, said)
        if claude is not None and claude.running and claude.tell(number, said):
            self._meanwhile.told(number, said)
            self._runner.hold_steps(True)
            self._show_said(f"heard: {said}")
        else:
            self._show_said(self._meanwhile.wait(number, said))

    def _show_said(self, line: str) -> None:
        if line and self._busy and not self.hud.asking:
            self.hud.show_news(line)

    def _not_for_freefall(self, text: str) -> None:
        closeness = voice.wake_closeness(text, self.settings.effective_wake_word)
        if closeness >= NEAR_MISS:  # for finding out why it did not react: numbers, no words
            log.info("heard something close to the wake word (%.2f), not close enough", closeness)
        self._pills.note(text)

    def _sleep(self) -> None:
        """The conversation is over: back to waiting for the wake word."""
        if self._awake:
            log.info("always listening: asleep, waiting for the wake word")
        self._awake = False
        self._drop_waiting()
        self._sync_pill()
