"""`freefall-win-setup`: a Start menu entry, a speech model, and a look at which planner is there.

Everything it does can be done again safely. Nothing is downloaded without saying how much."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from . import claude_engine, codex_win, gpu_speech, settings
from .voice import SPEECH_LANGUAGE

NO_SPEECH = "none"
RECOMMENDED = "recommended"
NO_ANSWER = f"Nobody answered. Say which with --speech: {RECOMMENDED}, whisper:turbo-gpu, whisper:small or {NO_SPEECH}."
MODELS = {  # what the user is told about each
    gpu_speech.SPEC: "1.6 GB, runs on the graphics card, most accurate, under a second a sentence",
    gpu_speech.SPARE: "250 MB, runs on any PC, one to two seconds a sentence",
}
ENOUGH_CARD_BYTES = 4 * 1024**3  # the big model takes about 2.4 GB of it
DISPLAY_CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
SHORTCUT = "Freefall for Windows.lnk"
PROGRESS_STEP = 5  # percent


def card_bytes() -> int:
    """The memory of the largest graphics card, as its driver reports it. 0 when unknown."""
    import winreg

    largest = 0
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS) as cards:
            for index in range(winreg.QueryInfoKey(cards)[0]):
                try:
                    with winreg.OpenKey(cards, winreg.EnumKey(cards, index)) as card:
                        size, _kind = winreg.QueryValueEx(card, "HardwareInformation.qwMemorySize")
                except OSError:  # not a card, or not readable by this user
                    continue
                largest = max(largest, size if isinstance(size, int) else 0)
    except OSError:
        return 0
    return largest


def recommended_speech() -> str:
    big = card_bytes() >= ENOUGH_CARD_BYTES and gpu_speech.card_available()
    return gpu_speech.SPEC if big else gpu_speech.SPARE


def choose_speech(ask: Callable[[str], str], tell: Callable[[str], None]) -> str:
    """Ask which speech model to download. Enter takes the recommended one."""
    best = recommended_speech()
    choices = [*sorted(MODELS, key=lambda name: name != best), NO_SPEECH]
    tell("Speech model (turns what you say into text on this PC):")
    for number, name in enumerate(choices, 1):
        about = MODELS.get(name, "typing only; run this again to add speech")
        tell(f"  {number}. {name}: {about}{' (recommended)' if name == best else ''}")
    while True:
        answer = ask(f"Choose 1 to {len(choices)} [1]: ").strip() or "1"
        if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1]


def speech_installed(name: str) -> bool:
    from freefall.audio import local_speech

    gpu_speech.register(local_speech, SPEECH_LANGUAGE)
    return local_speech.installed(name)


def install_speech(name: str, tell: Callable[[str], None]) -> None:
    from freefall.audio import local_speech

    if speech_installed(name):
        tell(f"{name} is already here.")
        return
    shown = -PROGRESS_STEP

    def progress(done: float) -> None:
        nonlocal shown
        percent = int(done * 100)
        if percent >= shown + PROGRESS_STEP:
            shown = percent
            tell(f"  {percent}%")

    tell(f"Downloading {name} from Hugging Face. Every file is checked against its known hash.")
    local_speech.install(name, progress)


def planners() -> dict[str, str | None]:
    """The planners found on this PC, by name, each with the program or None."""
    from freefall.providers import chatgpt

    codex_win.apply(chatgpt)
    return {settings.PLANNER_CLAUDE: claude_engine.find_claude(), settings.PLANNER_CODEX: chatgpt.find_codex()}


def add_shortcut(start_menu: Path | None = None) -> Path:
    """Put Freefall in the Start menu, for this user only."""
    from win32com.client import Dispatch

    folder = start_menu or settings.data_dir().parent / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    link = folder / SHORTCUT
    shortcut = Dispatch("WScript.Shell").CreateShortcut(str(link))
    shortcut.TargetPath = str(Path(sys.executable).parent / "freefall-win.exe")
    shortcut.WorkingDirectory = str(Path.home())
    shortcut.IconLocation = str(Path(__file__).parent / "freefall.ico")
    shortcut.Description = "Type or say what you want done on this PC"
    shortcut.Save()
    return link


def report_planners(found: dict[str, str | None], tell: Callable[[str], None]) -> str | None:
    """Say which planners are there. Returns the one to start with, or None."""
    for name, program in found.items():
        tell(f"{settings.PLANNER_NAMES[name]}: {program or 'not found'}")
    first = next((name for name, program in found.items() if program), None)
    if first is None:
        tell(
            "Freefall needs one of these to plan with. Install Claude Code (https://claude.com/claude-code) or the "
            "Codex CLI (https://developers.openai.com/codex/cli), sign in, and run freefall-win-setup again."
        )
    return first


def check(tell: Callable[[str], None]) -> int:
    """Say what is on this PC and what setup would pick. Changes nothing. 1 when there is no planner."""
    planner, best = report_planners(planners(), tell), recommended_speech()
    for name, about in MODELS.items():
        state = "installed" if speech_installed(name) else "not installed"
        tell(f"{name}: {state}{', recommended for this PC' if name == best else ''} ({about})")
    tell(f"Settings: {settings.settings_path()} ({'there' if settings.settings_path().exists() else 'not made yet'})")
    return 0 if planner else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freefall-win-setup", description="Set up Freefall for Windows")
    parser.add_argument(
        "--speech", choices=[RECOMMENDED, *MODELS, NO_SPEECH], help="the speech model to download, without asking"
    )
    parser.add_argument("--check", action="store_true", help="only say what is on this PC: change and download nothing")
    parser.add_argument("--no-shortcut", action="store_true", help="leave the Start menu alone")
    args = parser.parse_args(argv)
    if args.check:
        return check(print)
    new = not settings.settings_path().exists()
    chosen = settings.load()

    planner = report_planners(planners(), print)
    if new and planner is not None:
        chosen = chosen.with_(planner=planner)
    try:
        speech = args.speech or choose_speech(input, print)
    except EOFError:  # run by a script or an agent, with nobody at the keyboard
        print(f"\n{NO_ANSWER}")
        return 2
    speech = recommended_speech() if speech == RECOMMENDED else speech
    if speech != NO_SPEECH:
        from freefall.audio.local_speech import LocalSpeechError

        try:
            install_speech(speech, print)
        except LocalSpeechError as exc:
            print(f"The speech model was not installed: {exc}")
            return 1
        chosen = chosen.with_(speech_model=speech)
    settings.save(chosen)
    if not args.no_shortcut:
        print(f"Start menu: {add_shortcut().stem}")
    print("Done. Open Freefall for Windows from the Start menu, or run freefall-win.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
