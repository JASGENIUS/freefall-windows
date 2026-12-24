"""The models a service offers, asked from the service itself, for the settings window.

A key goes to the one service it belongs to, at an address written down here, and nothing else is sent with it.
OpenRouter, NVIDIA and Vercel show their lists to anyone, so they get no key."""

from __future__ import annotations

import json
import logging
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import api_keys
from .api_providers import API_PROVIDERS, is_model_name
from .words import COMPUTER

log = logging.getLogger("freefall_win")

TIMEOUT_S = 15.0  # for each answer on the line
WHOLE_LIST_S = 40.0  # for all of it: a service that sends a little at a time is not waited for
MAX_BYTES = 16 * 1024 * 1024  # OpenRouter's list is about 1 MB
MAX_MODELS = 2000  # the longest list has about 600
MAX_TITLE_CHARS = 80
REFUSED = frozenset({400, 401, 403})  # Google answers a wrong key with 400
# Names of models that cannot plan: they make pictures or sound, compare texts, or only judge them.
OTHER_WORK = re.compile(
    r"embed|rerank|retriev|whisper|\btts\b|speech|audio|transcri|translat|realtime|\blive\b|moderation|guard|safety|"
    r"topic-control|image|imagen|dall-e|\bveo\b|sora|lyria|video|robotics|detector|nvclip|gliner|starcoder|"
    r"deci(?:der|sion)|calibration|babbage|davinci|\baqa\b",
    re.IGNORECASE,
)

# NVIDIA lists these too, without a word about it. Each was asked with a picture on 2026-12-23: the first three
# cannot see one, the others are gone (404). Whoever wants one anyway can type its name.
NVIDIA_USELESS = frozenset(
    {
        "nvidia/nemotron-3-ultra-550b-a55b",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
        "poolside/laguna-xs-2.1",
        "google/gemma-3-12b-it",
        "google/gemma-3-4b-it",
        "nvidia/cosmos-reason2-8b",
    }
)


@dataclass(frozen=True)
class Model:
    name: str  # as the service calls it: what goes into the settings
    title: str
    sees: bool | None = True  # whether it takes pictures. None: the service does not say


class ListProblem(RuntimeError):
    """There is no list. The message is for the user and never holds the key."""


@dataclass(frozen=True)
class _Source:
    url: str
    read: Callable[[dict[str, Any]], Model | None]  # one entry of the answer, or None for a model that cannot plan
    key_header: str = ""  # empty: the list is public
    key_before: str = ""
    entries: str = "data"
    headers: tuple[tuple[str, str], ...] = ()


def _catalogued(service: str) -> Callable[[dict[str, Any]], Model | None]:
    """Upstream reads these two lists already, and knows which models see pictures and can use tools."""

    def read(entry: dict[str, Any]) -> Model | None:
        from freefall import catalog

        found = catalog.PARSERS[service](entry)
        if found is None or not found.drives_freefall() or found.id.endswith(":batch"):  # :batch answers hours later
            return None
        return Model(found.id, found.name)

    return read


def _named(entry: dict[str, Any]) -> Model | None:
    """A list with little more than names in it (OpenAI, NVIDIA)."""
    name = str(entry["id"])
    return None if OTHER_WORK.search(name) else Model(name, name, sees=None)


def _nvidia(entry: dict[str, Any]) -> Model | None:
    return None if entry["id"] in NVIDIA_USELESS else _named(entry)


def _gemini(entry: dict[str, Any]) -> Model | None:
    name = str(entry["name"]).removeprefix("models/")
    if "generateContent" not in entry.get("supportedGenerationMethods", ()) or OTHER_WORK.search(name):
        return None
    return Model(name, str(entry.get("displayName") or name), sees=None)


def _anthropic(entry: dict[str, Any]) -> Model | None:
    sees = ((entry.get("capabilities") or {}).get("image_input") or {}).get("supported")
    if sees is False or entry.get("lifecycle") == "retired":
        return None
    return Model(str(entry["id"]), str(entry.get("display_name") or entry["id"]), sees=sees)


def _deepseek(entry: dict[str, Any]) -> Model | None:
    takes = entry.get("input_modalities")
    if takes is not None and "image" not in takes:
        return None
    return Model(str(entry["id"]), str(entry.get("name") or entry["id"]), sees=None if takes is None else True)


SOURCES = {
    "openrouter": _Source("https://openrouter.ai/api/v1/models", _catalogued("openrouter")),
    "gemini": _Source(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
        _gemini,
        "x-goog-api-key",
        entries="models",
    ),
    "nvidia": _Source("https://integrate.api.nvidia.com/v1/models", _nvidia),
    "openai": _Source("https://api.openai.com/v1/models", _named, "authorization", "Bearer "),
    "anthropic": _Source(
        "https://api.anthropic.com/v1/models?limit=1000",
        _anthropic,
        "x-api-key",
        headers=(("anthropic-version", "2023-06-01"),),
    ),
    "deepseek": _Source("https://api.deepseek.com/models", _deepseek, "authorization", "Bearer "),
    "vercel": _Source("https://ai-gateway.vercel.sh/v1/models", _catalogued("vercel")),
}


def fetch(service: str) -> tuple[Model, ...]:
    """Every model of this service that may be able to plan, in the service's order. Raises ListProblem.

    Takes as long as the service does: not for the thread that draws the windows."""
    source, title = SOURCES[service], API_PROVIDERS[service].title
    if _is_elsewhere(service):
        raise ListProblem(f"{title} has another address on this {COMPUTER}. Type the name of the model you want.")
    # Not compressed: a small answer that unpacks to gigabytes would be past MAX_BYTES before it can be stopped.
    headers = {
        "accept": "application/json",
        "accept-encoding": "identity",
        "user-agent": "freefall-windows",
        **dict(source.headers),
    }
    if source.key_header:
        key, _where = api_keys.look_up(service)
        if not key:
            raise ListProblem(f"Add a key to see every {title} model.")
        headers[source.key_header] = f"{source.key_before}{key}"
    status, body = _get(source.url, headers, title)
    if status in REFUSED and source.key_header:
        raise ListProblem(f"{title} refused the key. Copy it again from the service's own page.")
    if status != 200:
        raise ListProblem(f"{title} did not send its list of models (error {status}).")
    return _read(source, body, title)


def _is_elsewhere(service: str) -> bool:
    """Whether the user has pointed the brain at another address for this service (FREEFALL_OPENAI_BASE_URL, or
    base_urls in the brain's own config file). The key is then for that address, and the usual one never gets it."""
    from freefall import config

    try:
        address = config.load_config().base_url_unchecked(service)
    except config.ConfigError:  # the brain will say what is wrong with it. Until then, nobody gets a key
        return True
    return address not in ("", config.DEFAULT_BASE_URLS.get(service, ""))


def _get(url: str, headers: dict[str, str], title: str) -> tuple[int, bytes]:
    """(status, body). Redirects are not followed, so a key never goes on to another address."""
    import httpx

    enough = time.monotonic() + WHOLE_LIST_S
    try:
        with (
            httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as client,
            client.stream("GET", url, headers=headers) as answer,
        ):
            body = bytearray()
            for part in answer.iter_raw():
                body += part
                if time.monotonic() > enough:
                    raise ListProblem(f"{title} takes too long to send its list of models.")
                if len(body) > MAX_BYTES:
                    raise ListProblem(f"{title} sent a list that is too long to be one.")
            return answer.status_code, bytes(body)
    except httpx.HTTPError as exc:
        log.info("the models of %s could not be listed: %s", title, type(exc).__name__)
        raise ListProblem(f"Freefall could not reach {title}. Check the internet connection.") from None


def _read(source: _Source, body: bytes, title: str) -> tuple[Model, ...]:
    try:
        entries = json.loads(body)[source.entries]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise ListProblem(f"{title} sent something that is not a list of models.") from None
    found: dict[str, Model] = {}
    for entry in entries if isinstance(entries, list) else ():
        try:
            model = source.read(entry)
        except (
            AttributeError,
            KeyError,
            OverflowError,
            TypeError,
            ValueError,
        ):  # one odd entry does not spoil the rest
            continue
        if model is not None and is_model_name(model.name):
            found.setdefault(model.name, Model(model.name, _plain(model.title) or model.name, model.sees))
        if len(found) >= MAX_MODELS:
            break
    if not found:
        raise ListProblem(f"{title} lists no model that Freefall can use with this key.")
    return tuple(found.values())


def _plain(title: str) -> str:
    """One line, without characters that cannot be seen or that turn the text around."""
    shown = (char for char in " ".join(title.split()) if not unicodedata.category(char).startswith("C"))
    return "".join(shown)[:MAX_TITLE_CHARS].strip()


def sends_key(service: str) -> bool:
    """Whether this service wants the key before it shows its list."""
    return bool(SOURCES[service].key_header)


def picks(service: str, listed: tuple[Model, ...] = ()) -> tuple[Model, ...]:
    """The models Freefall suggests, under the titles the service gives them. Once there is a list, those that are
    not on it are left out: this key cannot use them."""
    titles = {model.name: model.title for model in listed}
    names = [name for name in API_PROVIDERS[service].models if not listed or name in titles]
    return tuple(Model(name, titles.get(name, name)) for name in names)
