"""What this app adds to the brain for planning with an API key. Runs in the brain's process.

Upstream already talks to OpenRouter, Gemini, OpenAI, Anthropic, DeepSeek and Vercel. This adds NVIDIA, tells the
brain which more models point on a 0-1000 grid, and words its advice for this app's menu."""

from __future__ import annotations

import re
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from types import ModuleType
from typing import Any

from freefall import commands, config
from freefall import providers as registry
from freefall.brain import loop
from freefall.providers import _http, openai_compatible
from freefall.providers.base import Frame, Message, ProviderError, ToolSpec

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

KEY_ADVICE = "Check the key in Freefall's settings. They are in the tray menu."
MODEL_ADVICE = " Pick another model in Freefall's settings. They are in the tray menu."
REFUSED_KEY = re.compile(r"api[ _-]?key", re.IGNORECASE)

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
        pieces = super().stream(messages, images=images, tools=tools, max_tokens=max_tokens)
        if NO_THINKING.search(self.model) is None:  # a thought is only known to be one once it has ended
            yield without_thoughts("".join([text async for text in pieces]))
            return
        reply = WithoutThoughts()
        async for text in pieces:
            if shown := reply.feed(text):
                yield shown
        if last := reply.rest():
            yield last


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
