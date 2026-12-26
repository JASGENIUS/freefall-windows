import threading
import time
import types

import pytest

from freefall_win import voice


class FakeMicrophone:
    def __init__(self, on_sound, rate_hz, piece=0):
        self.hear, self.rate_hz, self.piece = on_sound, rate_hz, piece
        self.closed = False

    def close(self):
        self.closed = True


@pytest.fixture
def microphone(monkeypatch):
    opened = []

    def open_one(*how):
        opened.append(FakeMicrophone(*how))
        return opened[-1]

    monkeypatch.setattr(voice.desk, "open_microphone", open_one)
    return opened


def until(condition, seconds=10.0) -> bool:
    """The microphone opens and closes in the background. Waits only as long as that takes."""
    deadline = time.perf_counter() + seconds
    while not condition() and time.perf_counter() < deadline:
        time.sleep(0.002)
    return condition()


def test_recording_collects_audio_until_stopped(microphone):
    recorder = voice.Recorder()

    recorder.start()
    assert until(lambda: microphone) and recorder.recording and not recorder.hears
    microphone[0].hear(b"\x01\x00" * 10)
    hears = recorder.hears
    microphone[0].hear(b"\x02\x00" * 10)
    recorded = recorder.stop()

    assert hears and recorded == b"\x01\x00" * 10 + b"\x02\x00" * 10
    assert microphone[0].rate_hz == 24000 and until(lambda: microphone[0].closed) and not recorder.recording


def test_what_is_said_before_talking_counts_is_kept(microphone):
    """The first word: it is often said while the shortcut could still be a tap."""
    recorder = voice.Recorder()

    recorder.get_ready()
    assert until(lambda: microphone) and not recorder.recording
    microphone[0].hear(b"\x01\x00" * 10)
    recorder.start()
    microphone[0].hear(b"\x02\x00" * 10)

    assert recorder.stop() == b"\x01\x00" * 10 + b"\x02\x00" * 10 and len(microphone) == 1


def test_a_tap_closes_the_microphone_and_leaves_nothing_for_the_next_recording(microphone):
    recorder = voice.Recorder()
    recorder.get_ready()
    assert until(lambda: microphone)
    microphone[0].hear(b"\x01\x00" * 10)

    recorder.forget()
    assert until(lambda: microphone[0].closed)
    recorder.start()
    assert until(lambda: len(microphone) == 2)
    microphone[0].hear(b"\x07\x00" * 10)  # the old one's last sound comes late
    microphone[1].hear(b"\x02\x00" * 10)

    assert recorder.stop() == b"\x02\x00" * 10


@pytest.mark.parametrize("end", ["forget", "stop"])
def test_a_microphone_that_opens_after_it_was_let_go_is_closed_again(monkeypatch, end):
    opened, may_open = [], threading.Event()

    def slow(*how):
        may_open.wait(10)
        opened.append(FakeMicrophone(*how))
        return opened[-1]

    monkeypatch.setattr(voice.desk, "open_microphone", slow)
    recorder = voice.Recorder()
    recorder.start()

    getattr(recorder, end)()
    may_open.set()

    assert not recorder.recording and until(lambda: bool(opened) and opened[0].closed)


@pytest.fixture
def stuck(monkeypatch):
    """A sound system that never gets done with closing a microphone, as a Mac's did on 2026-12-25."""
    opened, may_close = [], threading.Event()

    class Stuck(FakeMicrophone):
        def close(self):
            may_close.wait(30)
            super().close()

    def open_one(*how):
        opened.append(Stuck(*how))
        return opened[-1]

    monkeypatch.setattr(voice.desk, "open_microphone", open_one)
    yield opened
    may_close.set()
    assert voice.wait_until_closed(10)


def test_a_microphone_that_never_closes_holds_nothing_up(stuck):
    recorder = voice.Recorder()

    recorder.start()
    assert until(lambda: stuck)
    stuck[0].hear(b"\x01\x00" * 10)
    first = recorder.stop()
    recorder.start()
    assert until(lambda: len(stuck) == 2)
    stuck[0].hear(b"\x07\x00" * 10)
    stuck[1].hear(b"\x02\x00" * 10)
    second = recorder.stop()

    assert (first, second) == (b"\x01\x00" * 10, b"\x02\x00" * 10)
    assert not stuck[0].closed and not voice.wait_until_closed(0.01)


def test_always_listening_goes_off_and_on_again_past_a_microphone_that_never_closes(stuck):
    heard = []
    listener = voice.Listener(heard.append)

    listener.start()
    listener.stop()
    off = listener.listening
    listener.start()
    for block in sound(0, 1.5) + sound(4000, 1.0) + sound(0, 1.0):
        stuck[0].hear(block)  # let go of: what it still says counts for nothing
    from_the_old_one = list(heard)
    for block in sound(0, 1.5) + sound(4000, 1.0) + sound(0, 1.0):
        stuck[1].hear(block)
    listener.stop()

    assert not off and from_the_old_one == [] and len(heard) == 1


def test_recording_stops_growing_at_the_time_limit(microphone):
    recorder = voice.Recorder()
    recorder.start()
    assert until(lambda: microphone)
    second = b"\x00\x00" * voice.RATE_HZ

    for _ in range(int(voice.MAX_TALK_S) + 5):
        microphone[0].hear(second)

    assert len(recorder.stop()) == int(voice.MAX_TALK_S) * len(second)


def test_starting_twice_keeps_one_microphone_and_stop_without_start_is_empty(microphone):
    recorder = voice.Recorder()

    assert recorder.stop() == b""
    recorder.start()
    recorder.start()
    assert until(lambda: microphone)
    recorder.stop()

    assert len(microphone) == 1


def test_a_microphone_that_will_not_open_is_reported_for_the_user(monkeypatch):
    def refuse(*_how):
        raise RuntimeError("no input device")

    monkeypatch.setattr(voice.desk, "open_microphone", refuse)
    recorder = voice.Recorder()

    recorder.start()

    assert until(lambda: bool(recorder.problem)) and "no input device" in recorder.problem
    recorder.stop()
    assert not recorder.recording and recorder.problem == ""


def test_transcribing_without_a_usable_model_says_why(monkeypatch):
    monkeypatch.setattr(voice, "speech_problem", lambda _model: "The speech model is not downloaded.")

    with pytest.raises(voice.VoiceError, match="not downloaded"):
        voice.transcribe("whisper:small", b"\x00\x00")


def in_background(monkeypatch, result):
    """Run transcribe_in_background with a stand-in transcriber; return (texts, errors)."""

    def fake(_model, _pcm):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(voice, "transcribe", fake)
    texts, errors, done = [], [], threading.Event()
    voice.transcribe_in_background(
        "m", b"", lambda t: (texts.append(t), done.set()), lambda e: (errors.append(e), done.set())
    )
    assert done.wait(5)
    return texts, errors


def test_heard_text_goes_to_the_text_callback(monkeypatch):
    assert in_background(monkeypatch, "open notepad") == (["open notepad"], [])


def test_silence_is_reported_as_not_caught(monkeypatch):
    assert in_background(monkeypatch, "") == ([], ["I did not catch that."])


def test_a_transcription_failure_goes_to_the_error_callback(monkeypatch):
    assert in_background(monkeypatch, voice.VoiceError("model broke")) == ([], ["model broke"])


def test_warming_loads_the_audio_system_and_a_ready_speech_model(monkeypatch):
    from freefall.audio import local_speech

    loaded, preloaded = threading.Event(), []
    monkeypatch.setattr(voice, "_load_audio_system", loaded.set)
    monkeypatch.setattr(voice, "speech_problem", lambda _model: None)
    monkeypatch.setattr(local_speech, "preload", preloaded.append)

    voice.warm("whisper:small")

    assert loaded.wait(5) and preloaded == ["whisper:small"]


def test_warming_skips_a_speech_model_that_is_not_ready(monkeypatch):
    from freefall.audio import local_speech

    preloaded = []
    monkeypatch.setattr(voice, "_load_audio_system", lambda: None)
    monkeypatch.setattr(voice, "speech_problem", lambda _model: "not downloaded")
    monkeypatch.setattr(local_speech, "preload", preloaded.append)

    voice.warm("whisper:small")

    assert preloaded == []


def test_a_speech_model_name_freefall_does_not_know_is_a_problem_not_a_crash(monkeypatch):
    # The real audio system, loading while later tests put a fake in its place, crashed Python on exit.
    monkeypatch.setattr(voice, "_load_audio_system", lambda: None)
    problem = voice.speech_problem("no-such-model")

    assert problem is not None and "no-such-model" in problem
    voice.warm("no-such-model")  # start-up must survive a bad name in settings.json


# ------------------------------------------------------------------ always listening
BLOCK = int(voice.RATE_HZ * voice.BLOCK_S)


def sound(level: int, seconds: float) -> list[bytes]:
    """Blocks of a square wave at `level`: its loudness is `level`."""
    one = (level.to_bytes(2, "little", signed=True) + (-level).to_bytes(2, "little", signed=True)) * (BLOCK // 2)
    return [one] * round(seconds / voice.BLOCK_S)


def cut(blocks: list[bytes]) -> list[bytes]:
    segmenter = voice.Segmenter()
    return [said for said in map(segmenter.feed, blocks) if said is not None]


def test_speech_between_two_silences_comes_out_as_one_utterance_with_its_start_kept():
    said = cut(sound(0, 1.0) + sound(4000, 1.0) + sound(0, 1.0))

    seconds = len(said[0]) / voice.BYTES_PER_SAMPLE / voice.RATE_HZ
    assert len(said) == 1 and 1.0 + voice.SPEECH_END_S <= seconds <= 1.0 + voice.SPEECH_END_S + voice.PRE_ROLL_S + 0.1


def test_a_pause_shorter_than_the_end_of_speech_does_not_split_an_utterance():
    said = cut(sound(0, 1.5) + sound(4000, 0.6) + sound(0, 0.3) + sound(4000, 0.6) + sound(0, 1.0))

    assert len(said) == 1


def test_two_things_said_with_a_real_pause_between_are_two_utterances():
    said = cut(sound(0, 1.5) + sound(4000, 0.6) + sound(0, 1.0) + sound(4000, 0.6) + sound(0, 1.0))

    assert len(said) == 2


def test_a_click_or_a_steady_hum_is_not_speech():
    click = cut(sound(0, 1.5) + sound(9000, 0.15) + sound(0, 1.5))
    hum = cut(sound(120, 5.0))

    assert click == [] and hum == []


def test_speech_must_stand_out_from_a_noisy_room():
    in_noise = cut(sound(600, 3.0) + sound(900, 1.0) + sound(600, 1.0))  # hardly louder than the room
    over_noise = cut(sound(600, 3.0) + sound(6000, 1.0) + sound(600, 1.0))

    assert in_noise == [] and len(over_noise) == 1


def test_someone_who_never_stops_talking_is_cut_at_the_limit():
    words = (sound(4000, 0.3) + sound(0, 0.12)) * int((voice.MAX_UTTERANCE_S + 4.0) / 0.42)

    said = cut(sound(0, 1.5) + words)

    longest = (int(voice.RATE_HZ * voice.MAX_UTTERANCE_S) + BLOCK) * voice.BYTES_PER_SAMPLE
    assert len(said) >= 1 and len(said[0]) <= longest and len(said[0]) > longest * 0.9


def test_a_sound_that_keeps_going_becomes_the_room_and_stops_counting_as_speech():
    said = cut(sound(0, 1.5) + sound(3000, 30.0))  # a fan switched on

    assert len(said) <= 1 and (not said or len(said[0]) < 8 * voice.RATE_HZ * voice.BYTES_PER_SAMPLE)


def test_loudness_of_nothing_is_zero():
    assert voice.loudness(b"") == 0.0 and voice.loudness(sound(300, 0.03)[0]) == pytest.approx(300)


def test_the_listener_hands_over_what_is_said_and_nothing_while_paused(microphone):
    heard = []
    listener = voice.Listener(heard.append)

    listener.start()
    listener.start()  # already open: no second microphone
    feed = microphone[0].hear
    for block in sound(0, 1.5):
        feed(block)
    listener.pause(True)
    for block in sound(4000, 1.0) + sound(0, 1.0):
        feed(block)
    during_push_to_talk = list(heard)
    listener.pause(False)
    for block in sound(4000, 1.0) + sound(0, 1.0):
        feed(block)
    listener.stop()
    listener.stop()

    assert len(microphone) == 1 and microphone[0].piece == BLOCK and until(lambda: microphone[0].closed)
    assert during_push_to_talk == [] and len(heard) == 1 and not listener.listening


def test_a_microphone_that_will_not_open_stops_always_listening_with_a_reason(monkeypatch):
    def refuse(*_how):
        raise OSError("no input device")

    monkeypatch.setattr(voice.desk, "open_microphone", refuse)
    listener = voice.Listener(lambda _pcm: None)

    with pytest.raises(voice.VoiceError, match="no input device"):
        listener.start()
    assert not listener.listening


@pytest.mark.parametrize(
    ("heard", "request_"),
    [
        ("Freefall, open Chrome.", "open Chrome."),
        ("Free fall open chrome", "open chrome"),
        ("Hey Freefall, what's on my screen?", "what's on my screen?"),
        ("Free-fall: stop", "stop"),
        ("Prefall, what is on my screen?", "what is on my screen?"),  # heard through a real microphone
        ("free full, stop", "stop"),
        ("Three fall open chrome", "open chrome"),
        ("The freefall button is broken", None),  # mentioned, not called
        ("is freefall working?", None),
        ("Freedom is nice", None),
        ("for all I know", None),
        ("FreeFall! search movies", "search movies"),
        ("Freefall.", ""),  # the wake word alone
        ("Thank you.", None),
        ("[INAUDIBLE]", None),
        ("(music) [BLANK_AUDIO]", None),
        ("I was falling freely", None),
        ("Feel free to call me later", None),
        ("free for all tonight", None),
        ("", None),
    ],
)
def test_only_what_starts_with_the_wake_word_is_a_request(heard, request_):
    assert voice.addressed(heard, "freefall") == request_


def test_without_a_wake_word_every_real_sentence_is_a_request():
    assert voice.addressed("open chrome", "") == "open chrome" and voice.addressed("[INAUDIBLE]", "") is None


@pytest.mark.parametrize(("said", "stops"), [("Stop.", True), ("cancel that", True), ("stop the music", False)])
def test_stop_means_stop_only_on_its_own(said, stops):
    assert voice.is_stop(said) is stops


def test_a_wake_word_of_two_words_is_matched_however_it_is_spaced():
    assert voice.addressed("Hey computer, open notepad", "hey computer") == "open notepad"
    assert voice.addressed("heycomputer open notepad", "hey computer") == "open notepad"
    assert voice.addressed("hey, where is the computer", "hey computer") is None


def test_any_failure_while_transcribing_still_reaches_the_error_callback(monkeypatch):
    texts, errors = in_background(monkeypatch, OSError("disk gone"))

    assert texts == [] and errors == ["Speech could not be transcribed: OSError"]


def test_an_error_while_handling_audio_is_logged_and_the_microphone_stays_open(microphone, caplog):
    def explode(_pcm):
        raise RuntimeError("boom")

    listener = voice.Listener(explode)
    listener.start()
    feed = microphone[0].hear

    for block in sound(0, 1.5) + sound(4000, 1.0) + sound(0, 1.0):
        feed(block)

    assert "could not be handled" in caplog.text and listener.listening


@pytest.mark.parametrize(
    "said", ["Stop stop stop", "no, stop!", "wait stop", "Stop it now.", "never mind", "okay cancel that"]
)
def test_urgent_ways_of_saying_stop_all_stop(said):
    assert voice.is_stop(said)


@pytest.mark.parametrize("said", ["stop the music", "don't stop", "", "never", "it is now"])
def test_a_sentence_that_only_mentions_stopping_does_not(said):
    assert not voice.is_stop(said)


def test_an_open_microphone_that_delivers_nothing_is_stalled(microphone, monkeypatch):
    now = [50.0]
    monkeypatch.setattr(voice.time, "monotonic", lambda: now[0])
    listener = voice.Listener(lambda _pcm: None)
    before = listener.stalled

    listener.start()
    now[0] += voice.STALLED_S + 1
    silent = listener.stalled
    microphone[0].hear(sound(0, 0.03)[0])

    assert not before and silent and not listener.stalled


def test_how_close_something_came_to_the_wake_word_is_a_number_without_words():
    assert voice.wake_closeness("Freefall, open notepad", "freefall") == 1.0
    assert 0.5 <= voice.wake_closeness("Free for open chrome", "freefall") < voice.WAKE_SIMILARITY
    assert voice.wake_closeness("[INAUDIBLE]", "freefall") == 0.0 and voice.wake_closeness("anything", "") == 0.0


def test_the_soft_start_of_a_word_is_kept_with_the_utterance():
    quiet_start = sound(100, 0.3)  # an "f": real sound, but too quiet to start an utterance

    said = cut(sound(0, 1.5) + quiet_start + sound(4000, 1.0) + sound(0, 1.0))

    assert len(said) == 1 and quiet_start[0] * len(quiet_start) in said[0]


def test_the_listener_remembers_the_loudest_sound_until_asked(microphone):
    listener = voice.Listener(lambda _pcm: None)
    listener.start()
    for block in sound(40, 0.3) + sound(700, 0.06) + sound(40, 0.3):
        microphone[0].hear(block)

    assert listener.take_loudest() == pytest.approx(700) and listener.take_loudest() == 0.0


@pytest.mark.parametrize("said", ["open notepad", "undo", "yes", "make it bigger please"])
def test_what_is_said_in_a_conversation_is_a_request(said):
    assert voice.worth_a_request(said)


@pytest.mark.parametrize("said", ["Thank you.", "you", "Okay.", "Thanks for watching!", "...", "a", "Bye."])
def test_what_a_speech_model_writes_for_noise_is_no_request(said):
    assert not voice.worth_a_request(said)


@pytest.mark.parametrize(
    "said",
    ["goodbye", "Good bye.", "okay goodbye", "turn off", "just turn off now", "stop listening", "be quiet", "shut up"],
)
def test_ways_of_saying_goodbye(said):
    assert voice.is_goodbye(said, "freefall")


@pytest.mark.parametrize(
    "said", ["bye Freefall", "Bye, free fall.", "buy freefall", "goodbye Prefall", "Freefall turn off"]
)
def test_the_name_may_come_last_and_then_a_plain_bye_counts(said):
    assert voice.is_goodbye(said, "freefall")


def test_a_plain_bye_needs_the_name_because_speech_models_write_it_for_noise():
    assert not voice.is_goodbye("Bye.", "freefall") and voice.is_goodbye("bye", "freefall", by_name=True)


@pytest.mark.parametrize(
    "said", ["turn off the lights", "shut the window", "be quick about it", "buy milk", "say goodbye to him", "stop"]
)
def test_a_request_that_only_contains_such_words_is_no_goodbye(said):
    assert not voice.is_goodbye(said, "freefall") and not voice.is_goodbye(said, "freefall", by_name=True)


def test_the_speech_model_is_told_the_language_and_given_more_threads(monkeypatch):
    from freefall.audio import local_speech

    monkeypatch.setattr(local_speech, "MODELS", dict(local_speech.MODELS))
    monkeypatch.setattr(local_speech, "THREADS", 4)

    voice._tune("whisper:small")
    voice._tune("whisper:small")  # again changes nothing

    assert (
        local_speech.MODELS["whisper:small"].languages == ("en",)
        and local_speech.THREADS == voice.desk.speech_threads()
    )
    assert local_speech.MODELS["parakeet:v3"].languages == ()


def test_a_request_in_another_alphabet_counts_in_a_conversation():
    assert voice.worth_a_request("открой блокнот") and voice.worth_a_request("メモ帳を開いて")


@pytest.mark.parametrize(
    "said", ["Perfect. Thank you.", "thanks", "Great job, thank you so much.", "nice", "That's perfect."]
)
def test_thanks_in_a_conversation_is_not_a_request(said):
    assert not voice.worth_a_request(said)


@pytest.mark.parametrize(
    "said", ["yes", "ok do it", "that is right, now close it", "good, now make it bold", "thank Sam for me"]
)
def test_an_answer_or_a_request_that_starts_politely_still_counts(said):
    assert voice.worth_a_request(said)


@pytest.mark.parametrize(
    "said",
    ["stop listing", "be quite", "turn of", "good by", "stop-listening.", "Thank you, goodbye.", "Thank you. Bye."]
    + ["Thanks, bye", "goodbye goodbye", "okay goodbye then", "go to sheep"],
)
def test_a_goodbye_heard_nearly_right_still_ends_the_conversation(said):
    assert voice.is_goodbye(said, "freefall")


@pytest.mark.parametrize(
    "said",
    ["turn on", "switch on", "stop the video", "turn off the lights", "be", "good", "turn it off", "switch it off"]
    + ["turn TV off", "turn PC off", "stop listening to me", "good boy", "bye", "okay bye bye then", "thank you"],
)
def test_what_is_only_a_little_like_a_goodbye_is_not_one(said):
    assert not voice.is_goodbye(said, "freefall")


@pytest.mark.parametrize("said", ["Stalk.", "stock", "Stopped.", "no, stalk", "Stalk, stalk", "wait stop stalk"])
def test_a_lone_word_that_sounds_like_stop_is_a_stop(said):
    assert voice.is_stop(said)


@pytest.mark.parametrize("said", ["check the stock price", "it stopped", "that stops now"])
def test_a_sentence_with_a_stop_soundalike_is_a_request(said):
    assert not voice.is_stop(said)


@pytest.mark.parametrize("said", ["yes, that's perfect", "yes, great", "okay great", "yeah nice", "alright thanks"])
def test_an_answer_that_ends_in_praise_still_counts(said):
    assert voice.worth_a_request(said)


def test_a_failed_transcription_is_written_to_the_log_without_what_was_said(speech, caplog):
    speech.failing.update({speech.card, speech.small})

    with caplog.at_level("WARNING", logger="freefall_win"), pytest.raises(voice.VoiceError):
        voice.transcribe(speech.card, b"\0\0")

    assert f"speech: {speech.card} failed" in caplog.text and f"speech: {speech.small} failed too" in caplog.text
    assert "the graphics card is gone" in caplog.text


@pytest.fixture
def speech(monkeypatch):
    """A stand-in for upstream's speech module: which models have a problem, which fail, what was run."""
    from freefall_win import gpu_speech

    state = types.SimpleNamespace(problems={}, failing=set(), ran=[], preloaded=[])

    class Transcription:
        def __init__(self, spec):
            self.spec = spec

        async def transcribe(self, _pcm, _rate):
            state.ran.append(self.spec)
            if self.spec in state.failing:
                raise RuntimeError("the graphics card is gone")
            return f" heard by {self.spec} "

    module = types.SimpleNamespace(
        problem=lambda spec: state.problems.get(spec),
        LocalTranscription=Transcription,
        preload=state.preloaded.append,
        MODELS={},
        THREADS=4,
    )
    monkeypatch.setattr(voice, "_speech", lambda: module)
    monkeypatch.setattr(voice, "_spares", {})
    state.card, state.small = gpu_speech.SPEC, gpu_speech.SPARE
    return state


def test_the_card_model_transcribes_when_it_can(speech):
    assert voice.transcribe(speech.card, b"\0\0") == f"heard by {speech.card}"
    assert voice.model_in_use(speech.card) == speech.card


def test_a_card_model_that_cannot_run_here_gives_way_to_the_small_one(speech):
    speech.problems[speech.card] = "needs the graphics card runtime"

    assert voice.speech_problem(speech.card) is None
    assert voice.model_in_use(speech.card) == speech.small
    assert voice.transcribe(speech.card, b"\0\0") == f"heard by {speech.small}"


def test_a_card_model_that_fails_mid_use_is_retried_on_the_small_one_and_stays_there(speech):
    speech.failing.add(speech.card)

    assert voice.transcribe(speech.card, b"\0\0") == f"heard by {speech.small}"
    assert voice.transcribe(speech.card, b"\0\0") == f"heard by {speech.small}"
    assert speech.ran == [speech.card, speech.small, speech.small]


def test_with_no_spare_the_problem_is_told(speech):
    speech.problems.update({speech.card: "not downloaded", speech.small: "not downloaded either"})

    assert voice.speech_problem(speech.card) == "not downloaded"
    with pytest.raises(voice.VoiceError, match="not downloaded"):
        voice.transcribe(speech.card, b"\0\0")


def test_a_failing_small_model_has_nothing_to_fall_back_to(speech):
    speech.failing.add(speech.small)

    with pytest.raises(voice.VoiceError, match="could not be transcribed"):
        voice.transcribe(speech.small, b"\0\0")
    assert speech.ran == [speech.small]


def test_when_the_spare_fails_too_the_error_is_told(speech):
    speech.failing.update({speech.card, speech.small})

    with pytest.raises(voice.VoiceError, match="could not be transcribed"):
        voice.transcribe(speech.card, b"\0\0")


def test_warming_loads_the_model_that_will_be_used(speech, monkeypatch):
    monkeypatch.setattr(voice, "_load_audio_system", lambda: None)
    speech.problems[speech.card] = "needs the graphics card runtime"

    voice.warm(speech.card)

    assert speech.preloaded == [speech.small]


@pytest.mark.parametrize(
    ("said", "stops"),
    [
        ("Why are you opening that game? Stop, stop, stop, stop.", True),
        ("no no wait stop stop", True),
        ("open the bus stop map", False),
        ("press stop on the video", False),
        ("don't stop", False),
    ],
)
def test_a_sentence_that_ends_in_repeated_stops_is_a_stop(said, stops):
    assert voice.is_stop(said) is stops


# ------------------------------------------------------------------ the speech model's memory
@pytest.fixture
def loaded(monkeypatch):
    """Upstream's speech module with a model in it, and how often memory went back to the system."""
    from freefall.audio import local_speech

    given_back = []
    monkeypatch.setattr(local_speech, "_model", object())
    monkeypatch.setattr(voice.desk, "give_back_memory", lambda: given_back.append(1))
    return local_speech, given_back


def rested() -> None:
    voice.rest()
    for thread in threading.enumerate():
        if thread.name == "freefall-speech-rest":
            thread.join(10)


def test_at_rest_the_speech_model_is_gone_and_its_memory_goes_back(loaded):
    local_speech, given_back = loaded

    rested()
    once = local_speech._model is None, len(given_back)
    rested()

    assert once == (True, 1) and len(given_back) == 1 and not local_speech._lock.locked()


def test_a_model_that_is_just_transcribing_stays(loaded):
    local_speech, given_back = loaded

    with local_speech._lock:
        rested()

    assert local_speech._model is not None and given_back == []


def test_memory_can_be_given_back_on_this_computer():
    assert voice.desk.give_back_memory() is None
