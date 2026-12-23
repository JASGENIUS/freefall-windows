import os
from types import SimpleNamespace

import pytest
from freefall.types import DisplayGeometry, Frame

from freefall_win import voice, win32
from freefall_win.session import find_frame, ordered_displays


def frame(seq):
    f = Frame(b"", 10, 10, 0.0)
    f.seq = seq
    return f


def test_find_frame_matches_by_sequence_number():
    frames = [frame(3), frame(4), frame(5)]

    assert find_frame(frames, 4) is frames[1]
    assert find_frame(frames, 9) is None


def test_find_frame_without_a_sequence_number_uses_the_newest():
    frames = [frame(3), frame(4)]

    assert find_frame(frames, None) is frames[1]
    assert find_frame([], None) is None


def test_the_captured_display_is_listed_first():
    main = DisplayGeometry(1, 0, 0, 1920, 1080, 1.0)
    side = DisplayGeometry(2, -1920, 136, 1920, 1080, 1.0, is_main=False)

    assert [d.display_id for d in ordered_displays([main, side], side)] == [2, 1]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("ctrl+space", (win32.MOD_CONTROL, 0x20)),
        ("Ctrl + Alt + Space", (win32.MOD_CONTROL | win32.MOD_ALT, 0x20)),
        ("alt+f", (win32.MOD_ALT, ord("F"))),
        ("win+shift+f2", (win32.MOD_WIN | win32.MOD_SHIFT, 0x71)),
    ],
)
def test_parse_hotkey_reads_modifiers_and_key(text, expected):
    assert win32.parse_hotkey(text) == expected


@pytest.mark.parametrize("text", ["space", "", "hyper+space", "ctrl+spacebar", "ctrl+", "ctrl+ö", "ctrl+ß", "ctrl+²"])
def test_parse_hotkey_rejects_what_it_does_not_know(text):
    with pytest.raises(ValueError):
        win32.parse_hotkey(text)


@pytest.mark.parametrize("text", ["shift+a", "shift+space", "ctrl+c", "ctrl+enter", "alt+f4", "win+l"])
def test_a_shortcut_that_people_use_all_the_time_is_in_the_way(text):
    assert win32.is_in_the_way(*win32.parse_hotkey(text))


@pytest.mark.parametrize("text", ["ctrl+space", "alt+space", "ctrl+alt+f", "ctrl+shift+1", "ctrl+win+enter"])
def test_a_shortcut_of_its_own_is_not_in_the_way(text):
    assert not win32.is_in_the_way(*win32.parse_hotkey(text))


def test_a_tap_is_too_short_to_be_speech():
    assert not voice.long_enough(b"\x00\x00" * 2400)  # 0.1 s
    assert voice.long_enough(b"\x00\x00" * 24000)  # 1 s


@pytest.mark.parametrize(
    ("kind", "pointed", "front", "ours"),
    [
        ("mouse_down", 7, 0, True),  # our Allow button
        ("mouse_down", 8, 7, False),  # another program's window, with ours in front
        ("mouse_down", 9, 0, False),  # our pointer or busy card: the click goes through to what is under it
        ("mouse_down", 0, 7, False),
        ("key_down", 8, 7, True),
        ("key_down", 7, 8, False),
    ],
)
def test_input_on_freefalls_own_windows_is_told_apart(monkeypatch, kind, pointed, front, ours):
    process_of, style_of = {7: os.getpid(), 8: 1, 9: os.getpid()}, {7: 0, 8: 0, 9: win32.WS_EX_TRANSPARENT}

    def process(hwnd, out):
        out._obj.value = process_of[hwnd]

    user32 = SimpleNamespace(
        GetWindowLongW=lambda hwnd, _index: style_of[hwnd],
        GetWindowThreadProcessId=process,
        GetForegroundWindow=lambda: front,
        WindowFromPoint=lambda _point: pointed,
    )
    monkeypatch.setattr(win32, "_user32", user32)
    monkeypatch.setattr(win32, "IS_WINDOWS", True)
    monkeypatch.setattr(win32, "cursor_pos", lambda: (10, 10))

    assert win32.meant_for_us(kind) is ours


def test_a_drag_in_progress_counts_as_holding_input(monkeypatch):
    down = set()
    monkeypatch.setattr(win32, "IS_WINDOWS", True)
    monkeypatch.setattr(win32, "key_is_down", lambda key: key in down)
    nothing = win32.holds_input()
    down.add(0x01)

    assert not nothing and win32.holds_input()
