"""The two microphones, over a stand-in for the sound system: the real one is only opened on GitHub's Macs."""

import ctypes
import sys
import types

import pytest

from freefall_win import mac_microphone, microphone

SOUND = b"\x01\x00" * 10


# ------------------------------------------------------------------ Windows
class FakeStream:
    def __init__(self, problem="", **options):
        self.options, self.problem, self.calls = options, problem, []

    def start(self):
        self.calls.append("start")
        if self.problem:
            raise RuntimeError(self.problem)

    def stop(self):
        self.calls.append("stop")

    def close(self):
        self.calls.append("close")


def portaudio(monkeypatch, **more):
    streams = []

    def open_stream(**options):
        streams.append(FakeStream(**options, **more))
        return streams[-1]

    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(RawInputStream=open_stream))
    return streams


def test_on_windows_it_hears_until_it_is_closed(monkeypatch):
    heard, streams = [], portaudio(monkeypatch)

    opened = microphone.Microphone(heard.append, 24000, 720)
    streams[0].options["callback"](bytearray(SOUND), 10, None, None)
    opened.close()

    assert heard == [SOUND] and streams[0].calls == ["start", "stop", "close"]
    assert streams[0].options["samplerate"] == 24000 and streams[0].options["blocksize"] == 720


def test_on_windows_one_that_does_not_start_is_not_kept_open(monkeypatch):
    streams = portaudio(monkeypatch, problem="no input device")

    with pytest.raises(RuntimeError, match="no input device"):
        microphone.Microphone(print, 24000)
    assert streams[0].calls == ["start", "close"]


# ------------------------------------------------------------------ a Mac
class FakeQueue:
    """Apple's audio queue, as far as Freefall uses it."""

    def __init__(self, **refuses):
        self.refuses, self.calls, self.waiting, self._pieces = refuses, [], [], []

    def _did(self, name):
        self.calls.append(name)
        return self.refuses.get(name, 0)

    def AudioQueueNewInput(self, sound, heard, *_nothing):
        self.sound, self.heard = sound, heard
        return self._did("new")

    def AudioQueueAllocateBuffer(self, _queue, size, piece):
        memory = ctypes.create_string_buffer(size)
        self._pieces.append((mac_microphone._Piece(size, ctypes.addressof(memory), 0), memory))
        piece.contents = self._pieces[-1][0]
        return self._did("allocate")

    def AudioQueueEnqueueBuffer(self, _queue, piece, *_nothing):
        self.waiting.append(piece)
        return 0

    def AudioQueueStart(self, *_nothing):
        return self._did("start")

    def AudioQueueStop(self, _queue, _now):
        return self._did("stop")

    def AudioQueueDispose(self, _queue, _now):
        return self._did("dispose")

    def says(self, said):
        piece = self.waiting.pop(0)
        ctypes.memmove(piece.contents.data, said, len(said))
        piece.contents.size = len(said)
        self.heard(None, None, piece, None, 0, None)


def audio_queue(monkeypatch, **refuses):
    queue = FakeQueue(**refuses)
    monkeypatch.setattr(mac_microphone, "_tools", lambda: queue)
    return queue


def test_on_a_mac_it_hears_until_it_is_closed_and_gives_every_piece_back(monkeypatch):
    heard, queue = [], audio_queue(monkeypatch)

    opened = mac_microphone.Microphone(heard.append, 24000, 720)
    waiting = len(queue.waiting)
    queue.says(SOUND)
    queue.says(SOUND * 2)
    still_waiting = len(queue.waiting)
    kept = opened in mac_microphone._open
    opened.close()
    queue.says(SOUND)

    assert heard == [SOUND, SOUND * 2] and waiting == still_waiting == mac_microphone.WAITING_PIECES
    assert queue.waiting[0].contents.capacity == 1440 and queue.sound.rate_hz == 24000
    assert queue.calls[-3:] == ["start", "stop", "dispose"] and kept and opened not in mac_microphone._open


def test_on_a_mac_trouble_with_one_piece_does_not_end_the_recording(monkeypatch, caplog):
    queue = audio_queue(monkeypatch)

    def refuse(_said):
        raise ValueError("not this one")

    opened = mac_microphone.Microphone(refuse, 24000)
    queue.says(SOUND)
    opened.close()

    assert len(queue.waiting) == mac_microphone.WAITING_PIECES and "could not be handled" in caplog.text


@pytest.mark.parametrize(("step", "closed"), [("new", False), ("allocate", True), ("start", True)])
def test_on_a_mac_one_that_does_not_open_says_so_and_is_not_kept(monkeypatch, step, closed):
    queue = audio_queue(monkeypatch, **{step: -66680})

    with pytest.raises(OSError, match="-66680"):
        mac_microphone.Microphone(print, 24000)
    assert ("dispose" in queue.calls) is closed and not mac_microphone._open
