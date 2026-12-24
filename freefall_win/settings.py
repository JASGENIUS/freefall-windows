"""The user's choices, kept in settings.json: in %APPDATA%\\Freefall, or on a Mac in Library/Application Support."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from . import api_providers, protocol
from .api_providers import API_PROVIDERS
from .words import IS_MAC, PRODUCT

PLANNER_CODEX = "codex"
PLANNER_CLAUDE = "claude"
PLANS = (PLANNER_CODEX, PLANNER_CLAUDE)  # subscriptions. The other planners need an API key
PLANNERS = (*PLANS, *API_PROVIDERS)
PLANNER_NAMES = {PLANNER_CODEX: "ChatGPT plan", PLANNER_CLAUDE: "Claude Code"}
PLANNER_NAMES |= {name: provider.title for name, provider in API_PROVIDERS.items()}
# Who receives the screen with each planner, in the words shown to the user.
PLANNER_RECIPIENTS = {
    PLANNER_CODEX: "OpenAI, through the Codex CLI signed in to your ChatGPT plan",
    PLANNER_CLAUDE: "Anthropic, through Claude Code signed in to your Claude plan",
}
PLANNER_RECIPIENTS |= {name: provider.recipient for name, provider in API_PROVIDERS.items()}
# What the brain plans with on a subscription. With Claude Code the brain's own model
# is the offline scripted one, so the brain sends the screen to nobody.
BRAIN_PROVIDERS = {PLANNER_CODEX: "chatgpt:", PLANNER_CLAUDE: "fake:demo"}

DEFAULT_HOTKEY = "ctrl+space"
MAC_SPEECH = "parakeet:v3"
DEFAULT_SPEECH_MODEL = MAC_SPEECH if IS_MAC else "whisper:small"
DEFAULT_CLAUDE_MODEL = "sonnet"
DEFAULT_WAKE_WORD = "freefall"
DISPLAY_ALL = -1  # every display at once
MAX_DISPLAY = 16
# Freefall's own pointer, by its name here. The drawings are in ui/parachute.py.
POINTERS = {"parachute": "Parachute", "arrow": "Arrow", "dot": "Dot"}
POINTER_COLOURS = ("white", "black", "orange", "yellow", "red", "pink", "green")
DEFAULT_POINTER, DEFAULT_POINTER_COLOUR = "parachute", "white"
WAKE_WORD = re.compile(r"|[A-Za-z][A-Za-z ]{2,22}[A-Za-z]")  # empty, or 4 to 24 letters and spaces
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\-\[\]]{0,63}")


@dataclass(frozen=True)
class Settings:
    planner: str = PLANNER_CODEX
    mode: str = protocol.MODE_DRY_RUN
    display: int = 0  # 0: the display the pointer is on; N: the Nth display; -1: all of them
    hotkey: str = DEFAULT_HOTKEY
    drive_consent: bool = False  # the user agreed to real mouse and keyboard input
    accepted_planners: tuple[str, ...] = ()  # planners whose recipient the user agreed to
    speech_model: str = DEFAULT_SPEECH_MODEL
    claude_model: str = DEFAULT_CLAUDE_MODEL
    confirmations: bool = True  # the safety gate asks before steps it finds risky
    transcript: bool = False  # keep requests, steps and answers in a local file, for finding out what went wrong
    listening: bool = False  # the microphone stays open and spoken requests need no shortcut
    # What a spoken request starts with while listening. Empty: everything said is a request.
    wake_word: str = DEFAULT_WAKE_WORD
    api_models: dict[str, str] = field(default_factory=dict)  # by service, where the user picked another model
    auto_update: bool = True  # look for a newer version by itself, and change to it when nothing is running
    pointer: str = DEFAULT_POINTER
    pointer_colour: str = DEFAULT_POINTER_COLOUR
    phone: bool = False  # the user's phone can be used to talk to Freefall
    phone_port: int = 0  # where it found the page last time. 0: not picked yet

    def with_(self, **changes: Any) -> Settings:
        return replace(self, **changes)

    @property
    def brain_provider(self) -> str:
        """What the brain plans with, as it names it: "gemini:gemini-4-hydrogen"."""
        if self.planner in BRAIN_PROVIDERS:
            return BRAIN_PROVIDERS[self.planner]
        return f"{self.planner}:{self.api_model(self.planner)}"

    def api_model(self, name: str) -> str:
        """The model to use with this service."""
        return self.api_models.get(name) or API_PROVIDERS[name].default_model

    def planning_with(self, planner: str, model: str) -> Settings:
        """These settings with this planner and model. A model name that is none is left out, and a service's default
        is not written down, so that it can get better with a new version."""
        new = self.with_(planner=planner)
        if planner == PLANNER_CLAUDE and is_model_name(model):
            return new.with_(claude_model=model)
        if planner in API_PROVIDERS and api_providers.is_model_name(model):
            others = {name: other for name, other in self.api_models.items() if name != planner}
            default = API_PROVIDERS[planner].default_model
            return new.with_(api_models=others if model == default else others | {planner: model})
        return new

    @property
    def effective_wake_word(self) -> str:
        """Always listening without a wake word is for Watch mode only: with the
        real mouse and keyboard, a sentence from a video or another person in
        the room must not become a task."""
        if not self.wake_word and self.effective_mode == protocol.MODE_DRIVE:
            return DEFAULT_WAKE_WORD
        return self.wake_word

    @property
    def effective_mode(self) -> str:
        """Drive only with consent; otherwise the safe default."""
        if self.mode == protocol.MODE_DRIVE and self.drive_consent:
            return protocol.MODE_DRIVE
        return protocol.MODE_DRY_RUN


def data_dir() -> Path:
    if IS_MAC:  # not "Freefall": that is the folder of upstream's own Mac app
        return Path.home() / "Library" / "Application Support" / PRODUCT
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Freefall"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def is_model_name(text: object) -> bool:
    """A model name as Claude Code takes it ("sonnet", "claude-opus-5-5", "opus[1m]").
    Nothing else may reach its command line."""
    return isinstance(text, str) and MODEL_NAME.fullmatch(text) is not None


def log_dir() -> Path:
    """Logs stay on this computer: the local, not the roaming, application folder."""
    if IS_MAC:
        return Path.home() / "Library" / "Logs" / PRODUCT
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Freefall" / "logs" if local else data_dir() / "logs"


def _api_models(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {name: raw[name] for name in API_PROVIDERS if api_providers.is_model_name(raw.get(name))}


def from_mapping(raw: object) -> Settings:
    """Settings from untrusted JSON: unknown or invalid values fall back to defaults."""
    defaults = Settings()
    if not isinstance(raw, dict):
        return defaults
    planner = raw.get("planner")
    mode = raw.get("mode")
    display = raw.get("display")
    accepted = raw.get("accepted_planners")
    hotkey = raw.get("hotkey")
    speech = raw.get("speech_model")
    claude_model = raw.get("claude_model")
    wake_word = raw.get("wake_word")
    pointer, colour = raw.get("pointer"), raw.get("pointer_colour")
    port = raw.get("phone_port")
    return Settings(
        planner=planner if planner in PLANNERS else defaults.planner,
        mode=mode if mode in protocol.MODES else defaults.mode,
        display=display if type(display) is int and DISPLAY_ALL <= display <= MAX_DISPLAY else defaults.display,
        hotkey=hotkey if isinstance(hotkey, str) and hotkey.strip() else defaults.hotkey,
        drive_consent=raw.get("drive_consent") is True,
        accepted_planners=tuple(p for p in accepted if p in PLANNERS) if isinstance(accepted, list) else (),
        speech_model=speech if isinstance(speech, str) and speech.strip() else defaults.speech_model,
        claude_model=claude_model if is_model_name(claude_model) else defaults.claude_model,
        confirmations=raw.get("confirmations") is not False,
        transcript=raw.get("transcript") is True,
        listening=raw.get("listening") is True,
        wake_word=wake_word.strip().lower()
        if isinstance(wake_word, str) and WAKE_WORD.fullmatch(wake_word)
        else defaults.wake_word,
        api_models=_api_models(raw.get("api_models")),
        auto_update=raw.get("auto_update") is not False,
        pointer=pointer if isinstance(pointer, str) and pointer in POINTERS else defaults.pointer,
        pointer_colour=colour if colour in POINTER_COLOURS else defaults.pointer_colour,
        phone=raw.get("phone") is True,
        phone_port=port if type(port) is int and 1024 <= port <= 65535 else defaults.phone_port,
    )


def load(path: Path | None = None) -> Settings:
    path = path or settings_path()
    try:
        return from_mapping(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):  # not there, not JSON, or not UTF-8 after an edit by hand
        return Settings()


def save(settings: Settings, path: Path | None = None) -> None:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    os.replace(temporary, path)
