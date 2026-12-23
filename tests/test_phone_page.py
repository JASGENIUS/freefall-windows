"""The sound the phone sends, made by the page's own code. Needs Node, which GitHub's test machines have."""

import json
import math
import shutil
import subprocess

import pytest

from freefall_win.phone_server import FILES, PAGE

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node is not installed")

PROGRAM = """
import { to16k, joined, loudness } from "%s";
const ask = JSON.parse(process.argv[1]);
const wave = (length) => Float32Array.from({ length }, (_, n) => ask.high * Math.sin((2 * Math.PI * ask.tone * n) / ask.rate));
const made = to16k(joined([wave(ask.rate).subarray(0, 100), wave(ask.rate).subarray(100)]), ask.rate);
console.log(JSON.stringify({ samples: Array.from(made), loud: loudness(wave(ask.rate)) }));
"""


def converted(rate: int, tone: float, high: float = 0.5) -> dict:
    program = PROGRAM % (PAGE / "sound.js").as_uri()
    done = subprocess.run(
        [NODE, "--input-type=module", "-e", program, json.dumps({"rate": rate, "tone": tone, "high": high})],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def strength(samples: list[int], tone: float) -> float:
    """How much of this tone is in the sound, 1.0 being as loud as can be."""
    middle = samples[1000:-1000]
    waves = [2 * math.pi * tone * n / 16000 for n in range(len(middle))]
    real = sum(s * math.cos(w) for s, w in zip(middle, waves, strict=True))
    turned = sum(s * math.sin(w) for s, w in zip(middle, waves, strict=True))
    return 2 * math.hypot(real, turned) / len(middle) / 32767


@needs_node
@pytest.mark.parametrize("rate", [48000, 44100, 24000, 16000, 8000])
def test_a_voice_comes_through_whatever_the_microphone_gives(rate):
    made = converted(rate, 1000)

    assert len(made["samples"]) == 16000 and strength(made["samples"], 1000) == pytest.approx(0.5, abs=0.01)
    assert made["loud"] == pytest.approx(0.5 / math.sqrt(2), abs=0.01)


@needs_node
def test_a_tone_too_high_for_the_speech_model_does_not_come_back_as_another():
    assert strength(converted(48000, 11000)["samples"], 5000) < 0.005


@needs_node
def test_a_scream_is_cut_and_does_not_wrap_around():
    samples = converted(48000, 440, high=3.0)["samples"]

    assert max(samples) == 32767 and min(samples) == -32768


def test_every_file_of_the_page_is_there_and_loads_nothing_from_elsewhere():
    for name, _kind in FILES.values():
        body = (PAGE / name).read_bytes()
        assert body and b"http://" not in body and b"https://" not in body
    page = (PAGE / "page.html").read_text(encoding="utf-8")
    assert "style=" not in page and "<style" not in page and "onclick" not in page  # the page's own rules forbid it


def test_the_page_never_puts_text_in_as_markup():
    script = (PAGE / "page.js").read_text(encoding="utf-8")

    assert "innerHTML" not in script and "eval(" not in script and "insertAdjacent" not in script
