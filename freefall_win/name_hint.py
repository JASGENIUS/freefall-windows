"""Telling Whisper which name to expect.

Whisper writes the words it finds likely, and a lone "Freefall" is not one of
them: it comes out as "3-4", "free for" or "recall", and then the wake word was
never said as far as this app can tell. Whisper can be given text that came
before the audio, and it then prefers the words in it. The speech library has
no setting for that, so this adds it to a loaded model.

The hint has a price: on a click or a fan the model now writes the hint itself,
"Freefall, stop.". So when the name turns up, the same audio is also read
without the hint. If there was nothing in it that way, the name was made up.
And what is said around the name must be in that second reading too, more or
less: noise must never open Notepad.
"""

from __future__ import annotations

import difflib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .words import NOTES_APP

log = logging.getLogger("freefall_win")

# How the name is used, as text that came before. Whisper copies its manner: the name, a comma, a request.
HINT = f"{{name}}, open {NOTES_APP}. {{name}}, stop."
BEFORE = "<|startofprev|>"  # Whisper's mark for text that came before the audio
BACKED = 0.4  # how much of a request the reading without the hint must have as well, 0 to 1
RUN = 3  # counted in runs of at least this many letters
ALONE = 2  # the name alone was said in something at most this many times as long
SPACE = "\u0120"  # how Whisper's vocabulary writes the space a word starts with


@dataclass(frozen=True)
class Expected:
    name: str
    nothing_said: Callable[[str], bool]  # whether a text is what the model writes for noise


_expected: Expected | None = None


def expect(name: str, nothing_said: Callable[[str], bool]) -> None:
    """From now on expect `name` in what is transcribed. An empty name: expect nothing."""
    global _expected
    _expected = Expected(name.strip(), nothing_said) if name.strip() else None


def _letters(text: str) -> str:
    return "".join(re.findall(r"\w", text.lower()))


def _longest_shared(a: str, b: str) -> int:
    return difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match().size


def _made_up(hinted: str, plain: str, expected: Expected) -> bool:
    """Whether the hinted reading is the hint coming back, going by the plain reading of the same audio."""
    if expected.nothing_said(plain):
        return True
    name, there = _letters(expected.name), _letters(plain)
    if _longest_shared(name, there) * 2 >= len(name):
        return False  # half the name is in both: "free for the lessons"
    request = _letters(hinted).replace(name, "")
    if not request:
        return len(there) > ALONE * len(name)
    shared = difflib.SequenceMatcher(None, request, there, autojunk=False).get_matching_blocks()
    backed = sum(run.size for run in shared if run.size >= min(RUN, len(request)))
    return backed < BACKED * len(request)


def _token_ids(model: Any, text: str) -> list[int]:
    """`text` in the model's own word pieces, the longest that fit first."""
    symbols = {byte: symbol for symbol, byte in model._byte_decoder.items()}
    ids = []
    for word in text.split():
        rest = SPACE + "".join(symbols[byte] for byte in word.encode("utf-8"))
        while rest:
            size = next(n for n in range(len(rest), 0, -1) if rest[:n] in model._tokens)
            ids.append(model._tokens[rest[:size]])
            rest = rest[size:]
    return ids


def add_to(model: Any) -> None:
    """Make a loaded Whisper model use the expected name. `model`: the speech library's own model object."""
    if not all(hasattr(model, part) for part in ("_decoding", "_decode_tokens", "_tokens", "_byte_decoder")):
        log.warning("speech: this model cannot be told which name to expect")
        return
    import numpy

    read = model._decoding

    def text_of(tokens: Any) -> str:
        return str(model._decode_tokens(tokens[0]).text)

    def read_expecting(audio: Any, start: Any, *limit: Any) -> Any:
        expected = _expected
        if expected is None or start.shape[0] != 1 or start.shape[-1] == 1:  # one mark alone: finding the language
            return read(audio, start, *limit)
        name = expected.name.title()
        before = numpy.array([[model._tokens[BEFORE], *_token_ids(model, HINT.format(name=name))]], dtype=start.dtype)
        hinted = read(audio, numpy.hstack((before, start)), *limit)[:, before.shape[1] :]
        if _letters(name) not in _letters(text_of(hinted)):
            return hinted
        plain = read(audio, start, *limit)
        return plain if _made_up(text_of(hinted), text_of(plain), expected) else hinted

    model._decoding = read_expecting
