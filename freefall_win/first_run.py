"""`freefall-win-setup`: a Start menu entry or a Mac app, a speech model, and a look at which planner is there.

Everything it does can be done again safely. Nothing is downloaded without saying how much."""

from __future__ import annotations

import argparse
import dataclasses
import getpass
import sys
from collections.abc import Callable
from pathlib import Path

from . import api_keys, claude_engine, codex_win, gpu_speech, mac_app, settings
from .api_providers import API_PROVIDERS
from .voice import SPEECH_LANGUAGE
from .words import COMPUTER, IS_MAC, KEY_STORE, MENU, PRODUCT, VARIABLE

NO_SPEECH = "none"
RECOMMENDED = "recommended"
PC_MODELS = {  # what the user is told about each
    gpu_speech.SPEC: "1.6 GB, runs on the graphics card, most accurate, under a second a sentence",
    gpu_speech.SPARE: "250 MB, runs on any PC, one to two seconds a sentence",
}
MAC_MODELS = {
    settings.MAC_SPEECH: "670 MB, a small part of a second a sentence",
    gpu_speech.SPARE: "250 MB, about a second a sentence",
}
MODELS = MAC_MODELS if IS_MAC else PC_MODELS
# Upstream's version of a model that was taken off Hugging Face, and one there with the same files. Upstream's hashes
# still decide whether a file is taken.
MOVED = {"36f28a2de19134f6ff12d6fe9da639041b92ae7f": "676e7dfc730a954fba4463b3c03611ab513fa273"}
NO_ANSWER = f"Nobody answered. Say which with --speech: {', '.join([RECOMMENDED, *MODELS])} or {NO_SPEECH}."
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
    if IS_MAC:
        return settings.MAC_SPEECH
    big = card_bytes() >= ENOUGH_CARD_BYTES and gpu_speech.card_available()
    return gpu_speech.SPEC if big else gpu_speech.SPARE


def choose_speech(ask: Callable[[str], str], tell: Callable[[str], None]) -> str:
    """Ask which speech model to download. Enter takes the recommended one."""
    best = recommended_speech()
    choices = [*sorted(MODELS, key=lambda name: name != best), NO_SPEECH]
    tell(f"Speech model (turns what you say into text on this {COMPUTER}):")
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

    model = local_speech.MODELS.get(name)
    if model is not None and model.revision in MOVED:
        local_speech.MODELS[name] = dataclasses.replace(model, revision=MOVED[model.revision])
    tell(f"Downloading {name} from Hugging Face. Every file is checked against its known hash.")
    local_speech.install(name, progress)


def planners() -> dict[str, str | None]:
    """The planners found on this PC, by name, each with the program or None."""
    from freefall.providers import chatgpt

    if not IS_MAC:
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


def add_to_system() -> str:
    """Put Freefall where the user opens programs. Returns where that is, for the user."""
    if IS_MAC:
        return f"App: {mac_app.install()}"
    return f"Start menu: {add_shortcut().stem}"


def report_planners(found: dict[str, str | None], tell: Callable[[str], None]) -> str | None:
    """Say which planners are there. Returns the one to start with, or None."""
    for name, program in found.items():
        tell(f"{settings.PLANNER_NAMES[name]}: {program or 'not found'}")
    keys = {name: source for name in API_PROVIDERS if (source := api_keys.source(name))}
    for name, source in keys.items():
        where = "saved" if source == api_keys.SAVED else f"in the {VARIABLE} {API_PROVIDERS[name].key_env}"
        tell(f"{settings.PLANNER_NAMES[name]}: API key {where}")
    # A key that only sits in a variable was put there for something else, and using it can cost money: the user picks
    # that service in the tray menu if they want it.
    saved = [name for name, source in keys.items() if source == api_keys.SAVED]
    first = next((name for name, program in found.items() if program), None) or next(iter(saved), None)
    if first is None and keys:
        tell(f"To plan with one of those keys, pick the service under Planner in Freefall's {MENU}.")
    elif first is None:
        tell(
            "Freefall needs something to plan with. Install Claude Code (https://claude.com/claude-code) or the "
            "Codex CLI (https://developers.openai.com/codex/cli) and sign in, or add an API key: Gemini has free "
            f"ones ({API_PROVIDERS['gemini'].key_page}), and freefall-win-setup --key gemini asks for it."
        )
    return first


def at_a_terminal() -> bool:
    """Whether a person can type here. `isatty` alone is not enough: on Windows it is also true for the null device,
    which is what an agent's commands often get, and asking there waits for ever."""
    if sys.stdin is None or not sys.stdin.isatty():
        return False
    import ctypes
    import msvcrt

    handle, mode = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno())), ctypes.c_ulong()
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


def enter_key(name: str, ask: Callable[[str], str], tell: Callable[[str], None]) -> int:
    """Ask for an API key and keep it in the system's own safe. Only for a person at a terminal."""
    provider = API_PROVIDERS[name]
    if IS_MAC:  # the keychain would trust every Python program with it, and ask when Freefall itself wants it
        tell(f"On a Mac you add the key in Freefall: open Settings in the {MENU} and pick {provider.title}.")
        return 2
    if not at_a_terminal():
        tell(f"Run this yourself in a terminal, so that nobody else sees the key: freefall-win-setup --key {name}")
        return 2
    tell(f"{provider.terms}\nGet a key: {provider.key_page}")
    try:
        api_keys.save(name, ask(f"Paste your {provider.title} key (it stays invisible) and press Enter: "))
    except api_keys.KeyProblem as exc:
        tell(str(exc))
        return 1
    tell(f"Saved in {KEY_STORE}. Pick {provider.title} under Planner in Freefall's {MENU}.")
    return 0


def check(tell: Callable[[str], None]) -> int:
    """Say what is on this PC and what setup would pick. Changes nothing. 1 when there is no planner."""
    planner, best = report_planners(planners(), tell), recommended_speech()
    for name, about in MODELS.items():
        state = "installed" if speech_installed(name) else "not installed"
        tell(f"{name}: {state}{f', recommended for this {COMPUTER}' if name == best else ''} ({about})")
    tell(f"Settings: {settings.settings_path()} ({'there' if settings.settings_path().exists() else 'not made yet'})")
    return 0 if planner or any(map(api_keys.source, API_PROVIDERS)) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="freefall-win-setup", description=f"Set up {PRODUCT}")
    parser.add_argument(
        "--speech", choices=[RECOMMENDED, *MODELS, NO_SPEECH], help="the speech model to download, without asking"
    )
    parser.add_argument(
        "--check", action="store_true", help=f"only say what is on this {COMPUTER}: change and download nothing"
    )
    parser.add_argument(
        "--no-shortcut", action="store_true", help="add nothing to the Start menu, or on a Mac to Applications"
    )
    parser.add_argument("--key", choices=list(API_PROVIDERS), help="enter an API key for this service, and stop")
    args = parser.parse_args(argv)
    if args.key:
        return enter_key(args.key, getpass.getpass, print)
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
        try:
            print(add_to_system())
        except (OSError, mac_app.AppError) as exc:
            print(f"Freefall could not be added to your programs: {exc}")
            return 1
    print(
        "Done. "
        + (
            "Open Freefall for Mac from your Applications."
            if IS_MAC
            else "Open Freefall for Windows from the Start menu, or run freefall-win."
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
