"""What this app adds to the brain for planning with an API key. Runs in the brain's process.

Upstream already talks to OpenRouter, Gemini, OpenAI, Anthropic, DeepSeek and Vercel. This adds NVIDIA, tells the
brain which more models point on a 0-1000 grid, and words its advice for this app's menu."""

from __future__ import annotations

import re
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from types import ModuleType
from typing import Any

import httpx
from freefall import commands, config
from freefall import providers as registry
from freefall.brain import loop
from freefall.providers import _http, openai_compatible
from freefall.providers.base import Frame, Message, ProviderError, ToolSpec

from .words import MENU

VENDOR = "nvidia"
BASE_URL = "https://integrate.api.nvidia.com/v1"
KEY_ENV = "NVIDIA_API_KEY"

# These write a position as 0 to 1000 across and down the picture, whatever its size. Read as pixels, every click
# would miss. MiniMax says so for M3, and Gemma does as Gemini does. For Nemotron and Qwen4 it is what others found
# (Qwen3-VL and Qwen3.5 are the same); upstream measured it for DeepSeek's Flash.
ON_THE_GRID = re.compile(r"nemotron-3\.5-super-vl|minimax-m3|qwen4|gemma-[34]|deepseek-(?:flash|v4\.1-flash)")
# This one answers without thinking first when asked to. The rest think, out of the same allowance as the answer.
NO_THINKING = re.compile(r"nemotron-3\.5-super-vl")
THINKING_ROOM = 2048
# NVIDIA keeps a request waiting for as long as a model is full. The brain would wait a minute, ask once more and then
# run into its time limit, which says nothing about the cause.
SILENT_S = 30.0

KEY_ADVICE = f"Check the key in Freefall's settings. They are in the {MENU}."
MODEL_ADVICE = f" Pick another model in Freefall's settings. They are in the {MENU}."
BLIND_ADVICE = "This model can't see pictures, so it can't use the screen." + MODEL_ADVICE
BUSY_ADVICE = "This model is too busy to answer right now. Try again later or pick another one in Freefall's settings."
REFUSED_KEY = re.compile(r"api[ _-]?key", re.IGNORECASE)
BLIND = re.compile(r"multimodal processing is not enabled", re.IGNORECASE)  # how NVIDIA says it, with status 200

OPEN, CLOSE = "<think>", "</think>"
THOUGHT_BEFORE = re.compile(r".*</think(?:ing)?>", re.IGNORECASE | re.DOTALL)
THOUGHT_LEFT_OPEN = re.compile(r"<think(?:ing)?>.*", re.IGNORECASE | re.DOTALL)


def without_thoughts(reply: str) -> str:
    """A whole reply without its thoughts. Some models never write the opening tag, so everything up to the last
    closing one goes. That can drop a step too many, which the brain plans again. A step too few would be run."""
    return THOUGHT_LEFT_OPEN.sub("", THOUGHT_BEFORE.sub("", reply, count=1))


class WithoutThoughts:
    """Takes `<think>...</think>` out of a reply as it streams in. A thought can hold a line such as
    "click 10 20", and the brain would run it."""

    def __init__(self) -> None:
        self._held = ""
        self._thinking = False

    def feed(self, text: str) -> str:
        self._held += text
        shown = ""
        while True:
            tag = CLOSE if self._thinking else OPEN
            before, found, after = self._held.partition(tag)
            if not found:
                break
            shown += "" if self._thinking else before
            self._held, self._thinking = after, not self._thinking
        keep = next((n for n in range(len(tag) - 1, 0, -1) if self._held.endswith(tag[:n])), 0)
        ready, self._held = self._held[: len(self._held) - keep], self._held[len(self._held) - keep :]
        return shown if self._thinking else shown + ready

    def rest(self) -> str:
        """What was held back in case it was the start of a tag."""
        held, self._held = self._held, ""
        return "" if self._thinking else held


class TooBusy(ProviderError):
    """The service took the request and then sent nothing."""


class NvidiaProvider(openai_compatible.OpenAICompatibleProvider):
    """NVIDIA's hosted models. NVIDIA refuses fields a model does not know, so only what all of them take is sent."""

    vendor = VENDOR

    def __init__(self, model: str, api_key: str | None, base_url: str):
        super().__init__(model, api_key, base_url)
        self.coordinate_space = commands.NORM1000

    def headers(self) -> dict[str, str]:
        if not self._key:
            raise ProviderError(f"no NVIDIA API key (set {KEY_ENV})")
        return {**super().headers(), "accept": "text/event-stream"}

    def payload(self, messages: list[Message], images: Sequence[Frame], max_tokens: int) -> dict[str, Any]:
        quick = NO_THINKING.search(self.model) is not None
        body = super().payload(messages, images, max_tokens if quick else max_tokens + THINKING_ROOM)
        body.pop("stream_options", None)
        return {**body, "reasoning_effort": "none"} if quick else body

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        pieces = self._in_time(super().stream(messages, images=images, tools=tools, max_tokens=max_tokens))
        if NO_THINKING.search(self.model) is None:  # a thought is only known to be one once it has ended
            yield without_thoughts("".join([text async for text in pieces]))
            return
        reply = WithoutThoughts()
        async for text in pieces:
            if shown := reply.feed(text):
                yield shown
        if last := reply.rest():
            yield last

    async def _in_time(self, pieces: AsyncIterator[str]) -> AsyncIterator[str]:
        """The pieces, unless NVIDIA goes silent. Another address keeps the time upstream gives it."""
        if self.base_url == BASE_URL:
            _http.client(self.base_url).timeout = httpx.Timeout(connect=10.0, read=SILENT_S, write=30.0, pool=10.0)
        silent = False
        try:
            async for text in pieces:
                yield text
        except httpx.ReadTimeout:
            silent = True
        if silent:  # raised out here: with the timeout as its cause, the brain would take it for a blip and ask again
            raise TooBusy(f"{VENDOR} sent nothing for a long time")


def create(model: str, settings: config.Config) -> NvidiaProvider:
    return NvidiaProvider(model, settings.api_key(VENDOR), settings.base_url(VENDOR))


def _model_space(upstream: Callable[[str], str]) -> Callable[[str], str]:
    def model_space(model: str) -> str:
        return commands.NORM1000 if ON_THE_GRID.search(model.lower()) else upstream(model)

    return model_space


def _next_step(upstream: Callable[[BaseException], str | None]) -> Callable[[BaseException], str | None]:
    def next_step(exc: BaseException) -> str | None:
        status = getattr(exc, "status", None)
        # Google answers a wrong key with 400, not 401.
        if status in (401, 403) or (status == 400 and REFUSED_KEY.search(str(exc))):
            return KEY_ADVICE
        if BLIND.search(str(exc)):
            return BLIND_ADVICE
        if isinstance(exc, TooBusy):
            return BUSY_ADVICE
        return upstream(exc)

    return next_step


def register() -> None:
    """Add all this to the brain. Once per process, before the brain reads its settings."""
    name = f"{registry.__name__}.{VENDOR}"
    if name in sys.modules:
        return
    module = ModuleType(name)
    module.create = create  # type: ignore[attr-defined]
    sys.modules[name] = module
    registry.VENDORS[VENDOR] = VENDOR
    config.DEFAULT_KEY_ENVS[VENDOR] = [KEY_ENV]
    config.DEFAULT_BASE_URLS[VENDOR] = BASE_URL
    openai_compatible.model_space = _model_space(openai_compatible.model_space)
    loop.next_step = _next_step(loop.next_step)
    _http.model_not_found_hint = lambda _model: MODEL_ADVICE
