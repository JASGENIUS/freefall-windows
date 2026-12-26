"""Voice: push to talk and always listening, turned into text on this computer.

The audio never leaves the machine. Recording uses the default input device;
transcription uses a speech model Freefall downloaded and hash-checked. While
always listening, what is said without the wake word is thrown away once it
has been transcribed: it is not kept, logged or sent anywhere.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import difflib
import gc
import logging
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from . import gpu_speech, name_hint, protocol
from .system import desk

log = logging.getLogger("freefall_win")
_closing: set[threading.Thread] = set()  # microphones that are being closed right now

RATE_HZ = protocol.AUDIO_RATE_HZ
MIN_TALK_S = 0.35
LOUD_VOICE = 3000.0  # loudness of somebody speaking up close
LEVEL_CHUNKS = 4  # how many of the last pieces of sound tell how loud it is right now
MAX_TALK_S = 60.0
BYTES_PER_SAMPLE = 2

# Always listening: where one thing said starts and ends.
BLOCK_S = 0.03  # the microphone is read in pieces this long
SPEECH_START_S = 0.12  # this much loud sound in a row starts an utterance
SPEECH_END_S = 0.6  # this much quiet ends it
PRE_ROLL_S = 0.5  # kept from before the start: a soft first sound ("f") is too quiet to start an utterance itself
MIN_SPEECH_S = 0.3  # shorter than this is a click or a cough, not speech
MAX_UTTERANCE_S = 20.0
QUIET_LEVEL = 150.0  # loudness (RMS of 16-bit samples) below which a microphone is silent
LOUDER_THAN_ROOM = 3.0  # speech is at least this many times the room's own noise
ROOM_WINDOW_S = 4.0  # the room's noise is measured over this long
ROOM_KNOWN_S = 1.0  # how much of it must have been heard before the measure is used
ROOM_SHARE = 0.1  # and is the level that only this share of that time was quieter than

WAKE_FILLERS = frozenset({"hey", "hi", "ok", "okay", "yo", "so", "and", "um", "uh"})
# How close what was heard must be to the wake word. Through a real microphone the speech model
# often gets it nearly right ("Prefall", "Free full"), and exact matching then hears nothing at all.
WAKE_SIMILARITY = 0.75
WAKE_START_SIMILARITY = 0.6  # for two heard words, how close the first must be to the wake word's start
STOP_WORDS = frozenset({"stop", "cancel", "nevermind"})
# What a speech model has written for "stop". They count like it: "no, stalk".
STOP_SOUNDALIKES = frozenset({"stalk", "stock"})
STOP_ALONE = frozenset({"stopped", "stops"})  # these only as the one word said
# What may stand around a stop word: "no, stop", "stop it now", "wait stop stop".
STOP_COMPANY = frozenset({"it", "now", "that", "no", "wait", "please", "never", "mind", "just"}) | WAKE_FILLERS
# What ends a conversation: Freefall goes back to waiting for the wake word.
GOODBYES = frozenset(
    {"goodbye", "good bye", "turn off", "switch off", "go to sleep", "stop listening", "be quiet", "shut up"}
)
# These only count with Freefall's name: a speech model writes "bye" for a click or a cough,
# and "buy" for "bye".
GOODBYES_BY_NAME = frozenset({"bye", "bye bye", "buy"})
# A goodbye heard nearly right still counts ("stop listing", "be quite"): the same number of
# words, each close to its own. Not "switch on", and not "turn it off", which is a request.
GOODBYE_WORD_SIMILARITY = 0.8
GOODBYE_MIN_LETTERS = 6
THANKS = frozenset({"thank", "thanks"})
GOODBYE_COMPANY = frozenset({"please", "now", "just", "then", "well", "alright", "for", "you"}) | THANKS | WAKE_FILLERS
# The speech model is told the language. Left to guess, it now and then hears a
# short English sentence as another language, and guessing costs time on every sentence.
SPEECH_LANGUAGE = "en"
STALLED_S = 3.0  # an open microphone that has delivered nothing for this long has stopped working
# What a speech model writes for a cough, a door or a hum when it has to write something.
PHANTOMS = frozenset(
    {"you", "thank you", "thanks", "thank you very much", "thanks for watching", "bye", "bye bye", "ok", "okay"}
    | {"so", "oh", "hmm", "uh", "um", "yeah", "the", "i", "a"}
)
# Said to Freefall in a conversation, but nothing to do: "Perfect, thank you." An answer to it only costs time.
PLEASANTRIES = frozenset(
    {"perfect", "thank", "thanks", "you", "great", "nice", "good", "cool", "awesome", "job", "very"}
    | {"much", "so", "that", "thats", "s", "is", "it", "well", "done", "work"}
)
# What a speech model writes for noise: "[INAUDIBLE]", "(music)", "*sigh*".
NOT_WORDS = re.compile(r"[\[(][^\])]*[\])]|\*[^*]*\*")


class VoiceError(RuntimeError):
    """The microphone or the speech model cannot be used. The message is for the user."""


_spares: dict[str, str] = {}  # a model that cannot run here or failed: what is used in its place until restart


def _speech() -> Any:
    """Upstream's on-device speech, with the graphics card model added. ImportError when it is not installed."""
    from freefall.audio import local_speech

    gpu_speech.register(local_speech, SPEECH_LANGUAGE)
    return local_speech


def _problem(model: str) -> str | None:
    try:
        return _speech().problem(model)
    except ImportError:
        return "On-device speech is not installed."
    except (KeyError, ValueError):  # a name from settings.json that is not a speech model
        return f'{model!r} is not a speech model Freefall knows. Set "speech_model" in settings.json.'


def _fall_back(model: str, why: str) -> str | None:
    """Switch a graphics card model to the processor's one, when that one can run. The spare, or None."""
    if model != gpu_speech.SPEC or _problem(gpu_speech.SPARE) is not None:
        return None
    log.warning("speech: %s cannot be used (%s), using %s until restart", model, why, gpu_speech.SPARE)
    _spares[model] = gpu_speech.SPARE
    return gpu_speech.SPARE


def model_in_use(model: str) -> str:
    """The model that transcribes when settings name `model`: itself, or its spare."""
    return _spares.get(model, model)


def speech_problem(model: str) -> str | None:
    """Why `model` cannot transcribe right now, or None when it can (itself, or through its spare)."""
    if model in _spares:
        return _problem(_spares[model])
    problem = _problem(model)
    if problem is not None and _fall_back(model, problem) is not None:
        return None
    return problem


def seconds(pcm: bytes) -> float:
    return len(pcm) / (RATE_HZ * BYTES_PER_SAMPLE)


def long_enough(pcm: bytes) -> bool:
    return len(pcm) >= int(RATE_HZ * MIN_TALK_S) * BYTES_PER_SAMPLE


class _Take:
    """One recording. The microphone opens in the background, for that can take a while; everything it hears is kept."""

    def __init__(self) -> None:
        self.problem = ""
        self.first_sound_s = 0.0  # how long the first sound took to come; 0 while there is none
        self._asked_at = time.monotonic()
        self._chunks: list[bytes] = []
        self._size = 0
        self._microphone = None
        self._over = False
        self._lock = threading.Lock()
        threading.Thread(target=self._open, name="freefall-microphone", daemon=True).start()

    def _open(self) -> None:
        if self._over:
            return
        try:
            opened = desk.open_microphone(self._on_audio, RATE_HZ)
        except Exception as exc:  # noqa: BLE001 - PortAudio raises its own error types
            self.problem = f"The microphone could not be opened: {exc}"
            return
        with self._lock:
            if not self._over:
                self._microphone = opened
                return
        _shut(opened)  # let go meanwhile

    def _on_audio(self, chunk: bytes) -> None:
        with self._lock:
            if self._over:
                return
            if not self._chunks:
                self.first_sound_s = time.monotonic() - self._asked_at
            if self._size + len(chunk) <= int(RATE_HZ * MAX_TALK_S) * BYTES_PER_SAMPLE:
                self._chunks.append(chunk)
                self._size += len(chunk)

    def latest(self) -> bytes:
        with self._lock:
            return b"".join(self._chunks[-LEVEL_CHUNKS:])

    def end(self) -> bytes:
        """Let go of the microphone and return what was recorded."""
        with self._lock:
            self._over = True
            opened, self._microphone = self._microphone, None
            recorded = b"".join(self._chunks)
        if opened is not None:  # else it is still opening, and closes itself
            _shut(opened)
        return recorded


class Recorder:
    """Records 16-bit mono audio from the default microphone.

    `get_ready` opens it before anyone knows whether the user is going to talk: a microphone takes a moment, on a Mac
    more than half a second, and the first word would be lost. `start` makes it a recording, `forget` drops it."""

    def __init__(self) -> None:
        self._take: _Take | None = None
        self.recording = False

    def get_ready(self) -> None:
        if self._take is None:
            self._take = _Take()

    def start(self) -> None:
        self.get_ready()
        self.recording = True

    @property
    def problem(self) -> str:
        """Why the microphone could not be opened."""
        return self._take.problem if self._take is not None else ""

    @property
    def first_sound_s(self) -> float:
        return self._take.first_sound_s if self._take is not None else 0.0

    @property
    def hears(self) -> bool:
        """Whether sound arrives by now. What is said before that is lost."""
        return self.first_sound_s > 0

    def level(self) -> float:
        """How loud it is right now: 0 is silence, 1 somebody speaking up close."""
        latest = self._take.latest() if self._take is not None else b""
        return min(1.0, (loudness(latest) / LOUD_VOICE) ** 0.5)

    def stop(self) -> bytes:
        """Let go of the microphone and return what was recorded."""
        take, self._take, self.recording = self._take, None, False
        return take.end() if take is not None else b""

    def forget(self) -> None:
        """It was a tap."""
        self.stop()


def _shut(microphone: Any) -> None:
    """In the background: closing takes a moment, and a sound system that hangs must not take Freefall with it."""

    def work() -> None:
        try:
            with contextlib.suppress(Exception):  # the device may have gone away
                microphone.close()
        finally:
            _closing.discard(threading.current_thread())

    if _closing:
        log.warning("microphone: %d let go of before still closing", len(_closing))
    thread = threading.Thread(target=work, name="freefall-microphone-off", daemon=True)
    _closing.add(thread)
    thread.start()


def wait_until_closed(seconds: float) -> bool:
    """Before Freefall ends: give the microphones it lets go of this long. False when one is still closing."""
    until = time.monotonic() + seconds
    for thread in tuple(_closing):
        thread.join(max(0.0, until - time.monotonic()))
    return not _closing


def loudness(block: bytes) -> float:
    """Root mean square of a block of 16-bit samples."""
    import numpy as np

    samples = np.frombuffer(block[: len(block) // BYTES_PER_SAMPLE * BYTES_PER_SAMPLE], np.int16)
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2))) if len(samples) else 0.0


class Segmenter:
    """Cuts a stream of microphone blocks into the separate things said.

    Speech is sound well above the room's own noise. An utterance starts after
    a short run of it and ends after a longer run of quiet. The room's noise
    is the quietest the last few seconds got: speech has gaps that reach it,
    while a fan or music that keeps going raises it, and so stops counting as
    speech."""

    def __init__(self, block_s: float = BLOCK_S) -> None:
        self._start_blocks = max(1, round(SPEECH_START_S / block_s))
        self._end_blocks = max(1, round(SPEECH_END_S / block_s))
        self._min_blocks = max(1, round(MIN_SPEECH_S / block_s))
        self._max_blocks = max(1, round(MAX_UTTERANCE_S / block_s))
        # The blocks that start an utterance pass through this buffer too, so it holds them and the pre-roll.
        self._before: deque[bytes] = deque(maxlen=max(1, round(PRE_ROLL_S / block_s)) + self._start_blocks)
        self._known_blocks = max(1, round(ROOM_KNOWN_S / block_s))
        self._levels: deque[float] = deque(maxlen=max(1, round(ROOM_WINDOW_S / block_s)))
        self.reset()

    def reset(self) -> None:
        """Forget the utterance in progress, if any."""
        self._blocks: list[bytes] = []
        self._speaking = False
        self._loud_run = self._quiet_run = self._loud_total = 0
        self._before.clear()

    def feed(self, block: bytes) -> bytes | None:
        """Take one block. Returns a whole utterance when this block ends one."""
        level = loudness(block)
        self._levels.append(level)
        # Nothing counts as speech until the room has been heard for a moment:
        # otherwise a fan would be taken for someone talking when listening starts.
        room = sorted(self._levels)[int(len(self._levels) * ROOM_SHARE)]
        loud = len(self._levels) >= self._known_blocks and level > max(QUIET_LEVEL, room * LOUDER_THAN_ROOM)
        if not self._speaking:
            if not loud:
                self._loud_run = 0
                self._before.append(block)
                return None
            self._loud_run += 1
            self._before.append(block)
            if self._loud_run < self._start_blocks:
                return None
            self._speaking, self._blocks = True, list(self._before)
            self._loud_total, self._quiet_run = self._loud_run, 0
            return None
        self._blocks.append(block)
        self._loud_total += loud
        self._quiet_run = 0 if loud else self._quiet_run + 1
        if self._quiet_run < self._end_blocks and len(self._blocks) < self._max_blocks:
            return None
        said, enough = b"".join(self._blocks), self._loud_total >= self._min_blocks
        self.reset()
        return said if enough else None


class Listener:
    """Always listening: keeps the microphone open and hands over each thing said.

    `on_utterance` gets the audio of one utterance, on the audio thread."""

    def __init__(self, on_utterance: Callable[[bytes], None]) -> None:
        self._on_utterance = on_utterance
        self._segmenter = Segmenter()
        self._microphone = None
        self._opening: object = None  # which microphone is listened to: one that is let go of may still say something
        self._paused = False
        self._last_audio = 0.0
        self._loudest = 0.0  # since take_loudest was last called

    @property
    def listening(self) -> bool:
        return self._microphone is not None

    @property
    def stalled(self) -> bool:
        """The microphone is open but no sound arrives: unplugged, switched, or lost over a sleep."""
        return self._microphone is not None and time.monotonic() - self._last_audio > STALLED_S

    def start(self) -> None:
        if self._microphone is not None:
            return
        self._segmenter = Segmenter()  # a new room to measure
        self._last_audio = time.monotonic()
        opening = self._opening = object()

        def heard(block: bytes) -> None:
            if self._opening is opening:
                self._on_audio(block)

        try:
            self._microphone = desk.open_microphone(heard, RATE_HZ, int(RATE_HZ * BLOCK_S))
        except Exception as exc:  # PortAudio raises its own error types
            raise VoiceError(f"The microphone could not be opened: {exc}") from exc

    def stop(self) -> None:
        opened, self._microphone, self._opening = self._microphone, None, None
        if opened is not None:
            _shut(opened)

    def take_loudest(self) -> float:
        """The loudest the microphone got since this was last asked. For telling a
        microphone that hears nothing from a wake word that was not made out."""
        loudest, self._loudest = self._loudest, 0.0
        return loudest

    def pause(self, paused: bool) -> None:
        """While paused (push to talk has the microphone) nothing is handed over."""
        self._paused = paused

    def _on_audio(self, block: bytes) -> None:
        self._last_audio = time.monotonic()
        try:
            if self._paused:
                self._segmenter.reset()
                return
            self._loudest = max(self._loudest, loudness(block))
            said = self._segmenter.feed(block)
            if said is not None:
                self._on_utterance(said)
        except Exception:  # an error here would end the microphone stream without a word
            log.exception("always listening: a block of audio could not be handled")


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def addressed(text: str, wake_word: str) -> str | None:
    """The request in something heard while always listening.

    None: it was not said to Freefall. "": only the wake word was said. With
    no wake word, everything that is words is a request."""
    text = NOT_WORDS.sub(" ", text).strip()
    words = text.split()
    if not _letters(text):
        return None
    wake = _letters(wake_word)
    if not wake:
        return text
    score, rest = _wake_match(words, wake_word)
    return " ".join(rest).lstrip(" ,.:;!?-").strip() if score >= WAKE_SIMILARITY else None


def wake_closeness(text: str, wake_word: str) -> float:
    """How close the start of something heard came to the wake word, 0 to 1. A number for the log: no words."""
    words = NOT_WORDS.sub(" ", text).split()
    return _wake_match(words, wake_word)[0] if words and _letters(wake_word) else 0.0


def _close(heard: str, wanted: str) -> float:
    return difflib.SequenceMatcher(None, heard, wanted).ratio()


def _wake_match(words: list[str], wake_word: str) -> tuple[float, list[str]]:
    """The best match of the wake word at the start of `words`: (closeness, the words after it).

    The speech model may write the word as two ("Free fall") or nearly right
    ("Prefall"). Only the very start counts, after a "hey" or "ok": a sentence
    that mentions the word later ("the freefall button") is not a request."""
    wake = _letters(wake_word)
    after_fillers = list(words)
    while after_fillers and _letters(after_fillers[0]) in WAKE_FILLERS:
        after_fillers = after_fillers[1:]
    best: tuple[float, list[str]] = (0.0, [])
    for start in (words, after_fillers):  # as said first: the wake word may itself begin with "hey"
        for count in range(1, min(len(start), len(wake_word.split()) + 1) + 1):
            first = _letters(start[0])
            if count > 1 and _close(first, wake[: len(first)]) < WAKE_START_SIMILARITY:
                continue  # "the freefall": the first word is no part of the wake word
            score = _close(_letters("".join(start[:count])), wake)
            if score > best[0]:
                best = (score, start[count:])
    return best


def is_stop(request: str) -> bool:
    """Whether something said means "stop what you are doing"."""
    words = re.sub(r"[^a-z ]", " ", request.lower().replace("never mind", "nevermind")).split()
    if len(words) == 1 and words[0] in STOP_ALONE:
        return True
    if words[-2:] == ["stop", "stop"]:  # "why are you opening that? Stop, stop, stop."
        return True
    stops = STOP_WORDS | STOP_SOUNDALIKES
    return any(w in stops for w in words) and all(w in stops or w in STOP_COMPANY for w in words)


def _two_word_name(first: str, second: str, wake: str) -> bool:
    """Whether two words are the wake word written as two ("free fall"), and not a word and then the name."""
    starts_it = _close(first, wake[: len(first)]) >= WAKE_START_SIMILARITY
    return starts_it and _close(first + second, wake) >= WAKE_SIMILARITY


def is_goodbye(said: str, wake_word: str = "", *, by_name: bool = False) -> bool:
    """Whether something said ends the conversation: "goodbye", "turn off", "bye Freefall".

    `by_name`: the wake word came first and is no longer in `said`. It may
    also come last, so it is looked for here too."""
    words = re.sub(r"[^a-z ]", " ", said.lower()).split()
    wake, rest, index = _letters(wake_word), [], 0
    while index < len(words):
        if wake and _close(words[index], wake) >= WAKE_SIMILARITY:
            by_name, index = True, index + 1
        elif wake and index + 1 < len(words) and _two_word_name(words[index], words[index + 1], wake):
            by_name, index = True, index + 2
        else:
            rest.append(words[index])
            index += 1
    kept = [w for w in rest if w not in GOODBYE_COMPANY]
    kept = [w for i, w in enumerate(kept) if i == 0 or w != kept[i - 1]]  # "goodbye goodbye", "bye bye"
    phrase = " ".join(kept)
    # A bare "bye" is what a speech model writes for a click. With the name or a thank you, somebody said it.
    meant = by_name or any(w in THANKS for w in rest)
    return phrase in GOODBYES or (meant and phrase in GOODBYES_BY_NAME) or _nearly_a_goodbye(kept)


def _nearly_a_goodbye(words: list[str]) -> bool:
    if len("".join(words)) < GOODBYE_MIN_LETTERS:
        return False
    for goodbye in GOODBYES:
        wanted = goodbye.split()
        if len(wanted) == len(words) and all(
            _close(heard, word) >= GOODBYE_WORD_SIMILARITY for heard, word in zip(words, wanted, strict=True)
        ):
            return True
    return False


def worth_a_request(said: str) -> bool:
    """Whether something said without the wake word, while Freefall is awake, is worth acting on."""
    words = re.findall(r"\w+", said.lower())  # any alphabet: a request need not be in English
    if nothing_said(said):
        return False
    thanks = {"thank", "thanks", "perfect", "great", "nice", "awesome", "cool"}
    return not (all(w in PLEASANTRIES for w in words) and any(w in thanks for w in words))


def nothing_said(text: str) -> bool:
    """Whether this is what a speech model writes for a click, a cough or a fan."""
    words = re.findall(r"\w+", NOT_WORDS.sub(" ", text).lower())  # "*sigh*" is no words either
    return " ".join(words) in PHANTOMS or len("".join(words)) < 2


def expect(wake_word: str) -> None:
    """Tell the speech model to expect the wake word, which it otherwise often writes as something else."""
    name_hint.expect(wake_word, nothing_said)


def transcribe(model: str, pcm: bytes) -> str:
    """Speech to text on this computer. Raises VoiceError with a reason for the user."""
    problem = speech_problem(model)
    if problem:
        raise VoiceError(problem)
    use = model_in_use(model)
    try:
        return _recognise(use, pcm)
    except Exception as exc:  # the model runtime raises several error types
        log.warning("speech: %s failed", use, exc_info=True)  # the error, not what was said
        spare = _fall_back(use, type(exc).__name__)  # a graphics card can be busy or gone
        if spare is None:
            raise VoiceError(f"Speech could not be transcribed: {exc}") from exc
    try:
        return _recognise(spare, pcm)
    except Exception as exc:
        log.warning("speech: %s failed too", spare, exc_info=True)
        raise VoiceError(f"Speech could not be transcribed: {exc}") from exc


def _recognise(model: str, pcm: bytes) -> str:
    local_speech = _speech()
    _tune(model)
    return str(asyncio.run(local_speech.LocalTranscription(model).transcribe(pcm, RATE_HZ))).strip()


def _tune(model: str) -> None:
    """Before the speech model loads: tell it the language, and give it more of the processor.

    Upstream lets its Whisper models guess the language and runs them on four
    threads. Both are settings of the library, changed here in its tables."""
    local_speech = _speech()
    local_speech.THREADS = desk.speech_threads()
    spec = local_speech.MODELS.get(model)
    if spec is not None and spec.kind == "whisper" and not spec.languages:
        local_speech.MODELS[model] = dataclasses.replace(spec, languages=(SPEECH_LANGUAGE,))


def transcribe_in_background(
    model: str, pcm: bytes, on_text: Callable[[str], None], on_error: Callable[[str], None]
) -> None:
    """Transcribe on a worker thread; exactly one of the callbacks runs, on that thread."""

    def work() -> None:
        try:
            text = transcribe(model, pcm)
        except VoiceError as exc:
            on_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - the caller waits for one of the two callbacks, whatever went wrong
            on_error(f"Speech could not be transcribed: {type(exc).__name__}")
            return
        if text:
            on_text(text)
        else:
            on_error("I did not catch that.")

    threading.Thread(target=work, name="freefall-speech", daemon=True).start()


def _load_audio_system() -> None:
    with contextlib.suppress(Exception):  # no microphone support: start() says so when it matters
        desk.warm_up_microphone()


def rest() -> None:
    """Let go of the speech model until somebody speaks again. In the background: it takes a moment."""

    def work() -> None:
        local_speech = sys.modules.get("freefall.audio.local_speech")
        if local_speech is None or not local_speech._lock.acquire(blocking=False):
            return  # never loaded, or busy with something said right now
        try:
            loaded, local_speech._model = local_speech._model is not None, None
        finally:
            local_speech._lock.release()
        if loaded:
            gc.collect()
            desk.give_back_memory()
            log.info("speech model: at rest, its memory is free")

    threading.Thread(target=work, name="freefall-speech-rest", daemon=True).start()


def wake(model: str) -> None:
    """Somebody starts to speak: load the model meanwhile, if it is not there."""
    if speech_problem(model) is None:
        use = model_in_use(model)
        _tune(use)
        _speech().preload(use)


def warm(model: str) -> None:
    """Get ready ahead of the first spoken request: the audio system (about
    half a second otherwise lost from the first recording) and the speech model."""
    threading.Thread(target=_load_audio_system, name="freefall-audio-warm", daemon=True).start()
    if speech_problem(model) is None:
        use = model_in_use(model)
        log.info("speech model: %s", use)
        wake(model)
