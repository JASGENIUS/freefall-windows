"""Telling the speech model which name to expect, and not believing it when there was only noise."""

from __future__ import annotations

import types

import numpy as np
import pytest

from freefall_win import name_hint, voice

START = np.array([[1, 2, 3, 4]], dtype=np.int64)  # the marks a transcription starts with
WORDS = {100: "Freefall, stop.", 101: "Thank you.", 102: "3-4", 103: "open the door", 104: "3-4, stop."}


class FakeWhisper:
    """The parts of the speech library's Whisper that the hint touches."""

    def __init__(self, hinted: int, plain: int) -> None:
        symbols = [chr(c) for c in range(ord("!"), ord("~") + 1)]
        self._byte_decoder = {s: ord(s) for s in symbols}
        pieces = [name_hint.SPACE, name_hint.SPACE + "Free", "fall", *symbols, name_hint.BEFORE]
        self._tokens = {piece: 1000 + i for i, piece in enumerate(pieces)}
        self.hinted, self.plain = hinted, plain
        self.starts: list[list[int]] = []

    def _decoding(self, _audio, start, max_length=448):
        self.starts.append(start[0].tolist())
        said = self.hinted if start.shape[-1] > START.shape[-1] else self.plain
        return np.hstack((start, np.array([[said]])))

    def _decode_tokens(self, tokens):
        return types.SimpleNamespace(text="".join(WORDS.get(int(t), "") for t in tokens))


@pytest.fixture(autouse=True)
def expecting_nothing(monkeypatch):
    monkeypatch.setattr(name_hint, "_expected", None)


def heard(model: FakeWhisper) -> str:
    tokens = model._decoding("audio", START)
    assert tokens[0, : START.shape[-1]].tolist() == START[0].tolist()  # the hint itself is not in the answer
    return model._decode_tokens(tokens[0]).text


def test_without_a_name_the_model_reads_as_before():
    model = FakeWhisper(hinted=100, plain=102)
    name_hint.add_to(model)

    assert heard(model) == "3-4" and model.starts == [START[0].tolist()]


def test_the_expected_name_is_given_before_the_audio():
    model = FakeWhisper(hinted=100, plain=104)
    name_hint.add_to(model)
    voice.expect("freefall")

    assert heard(model) == "Freefall, stop."
    first = model.starts[0]
    names = [model._tokens[name_hint.SPACE + "Free"], model._tokens["fall"]]
    assert first[0] == model._tokens[name_hint.BEFORE] and first[1:3] == names and first[-4:] == START[0].tolist()


def test_a_name_made_up_from_noise_is_not_believed():
    model = FakeWhisper(hinted=100, plain=101)
    name_hint.add_to(model)
    voice.expect("freefall")

    assert heard(model) == "Thank you."


def test_what_does_not_hold_the_name_is_read_only_once():
    model = FakeWhisper(hinted=103, plain=102)
    name_hint.add_to(model)
    voice.expect("freefall")

    assert heard(model) == "open the door" and len(model.starts) == 1


def test_finding_the_language_is_left_alone():
    model = FakeWhisper(hinted=100, plain=102)
    name_hint.add_to(model)
    voice.expect("freefall")

    model._decoding("audio", START[:, :1], 3)

    assert model.starts == [[1]]


def test_an_empty_name_ends_the_expecting():
    voice.expect("freefall")
    voice.expect("  ")

    assert name_hint._expected is None


def test_a_model_of_another_make_is_left_as_it_is(caplog):
    model = types.SimpleNamespace()
    with caplog.at_level("WARNING", logger="freefall_win"):
        name_hint.add_to(model)
        name_hint.add_to(None)

    assert vars(model) == {} and "cannot be told" in caplog.text


@pytest.mark.parametrize("text", ["", ".", "you", "Thank you.", "Bye.", "*sigh*", "[music]"])
def test_what_a_model_writes_for_noise(text):
    assert voice.nothing_said(text)


@pytest.mark.parametrize("text", ["3-4", "recall", "stop", "Free for all."])
def test_what_a_model_writes_for_speech(text):
    assert not voice.nothing_said(text)


@pytest.mark.parametrize(
    ("hinted", "plain", "made_up"),
    [
        ("Freefall, open Notepad.", "Whoosh.", True),  # the hint coming back from noise
        ("Freefall, stop.", "Shh shh", True),
        ("Freefall, open Notepad. Freefall, stop.", "I'm going to go.", True),
        ("Freefall, open Notepad.", "3-4 open notepad", False),  # said, and only the name was misread
        ("Freefall, open Notepad.", "Revolve, open no pet.", False),
        ("Freefall, stop.", "Revolve. Stop.", False),
        ("Freefall.", "recall", False),
        ("Freefall, open, and open.", "Shh. I'm going.", True),  # the hint, garbled
        ("Freefall, close the tab.", "3-4 close the tab", False),
        ("If I say Freefall goodbye, or Freefall stop", "if i say free fall goodbye or free fall stop", False),
        ("Freefall.", "I'm going to go ahead and put it there.", True),  # far too much for one word
        ("Freefall, go.", "Recall go", False),
        ("Freefall, it listens.", "This is free for the lessons", False),  # half the name in both readings
    ],
)
def test_a_request_must_be_in_the_plain_reading_too(hinted, plain, made_up):
    assert name_hint._made_up(hinted, plain, name_hint.Expected("freefall", voice.nothing_said)) is made_up
