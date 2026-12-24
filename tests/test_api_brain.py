"""What the app adds to the brain. `scripts/smoke_api.py` runs all of it in a real brain."""

import asyncio

import httpx
import pytest
from freefall import commands
from freefall.config import Config, load_config
from freefall.providers import _http, get_provider, openai_compatible
from freefall.providers.base import Frame, Message, ProviderError, blip_delay

from freefall_win import api_brain

SUPER, MINIMAX = "nvidia/nemotron-3.5-super-vl-120b-a12b", "minimaxai/minimax-m3.1-flash"
ASKED = [Message("user", "click the button")]


@pytest.fixture
def nvidia(monkeypatch):
    api_brain.register()
    api_brain.register()  # twice is the same as once
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-made-up")
    return lambda model: get_provider(f"nvidia:{model}", Config())


@pytest.mark.parametrize("size", [1, 2, 3, 7, 500])
def test_thoughts_never_reach_the_brain_however_the_reply_is_cut(size):
    reply = '<think>maybe\nclick 10 20\n</think>click 500 500\nsay "1 < 2"\n<think>\npress return'
    filtered = api_brain.WithoutThoughts()

    shown = "".join(filtered.feed(reply[i : i + size]) for i in range(0, len(reply), size)) + filtered.rest()

    assert shown == 'click 500 500\nsay "1 < 2"\n'


def test_text_that_only_looks_like_a_tag_is_kept():
    filtered = api_brain.WithoutThoughts()

    assert filtered.feed('type "a<thi') + filtered.rest() == 'type "a<thi'


def test_nvidia_is_asked_at_its_own_address_on_the_grid(nvidia):
    provider = nvidia(SUPER)

    assert provider.base_url == api_brain.BASE_URL and provider.coordinate_space == commands.NORM1000
    assert provider.headers()["authorization"] == "Bearer nvapi-made-up"


def test_nvidia_without_a_key_sends_nothing(nvidia, monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY")

    with pytest.raises(ProviderError, match="no NVIDIA API key"):
        nvidia(SUPER).headers()


def test_a_model_that_can_answer_at_once_is_asked_to_and_the_others_get_room_to_think(nvidia):
    picture = [Frame(b"x", 10, 10, 0.0)]
    quick, slow = (nvidia(model).payload(ASKED, picture, 600) for model in (SUPER, MINIMAX))

    assert quick["reasoning_effort"] == "none" and quick["max_tokens"] == 600
    assert "reasoning_effort" not in slow and slow["max_tokens"] == 600 + api_brain.THINKING_ROOM
    assert "stream_options" not in quick and quick["messages"][-1]["content"][0]["type"] == "image_url"


@pytest.mark.parametrize(
    ("model", "space"),
    [
        ("nvidia/nemotron-3.5-super-vl:free", commands.NORM1000),
        ("minimax/minimax-m3.1-flash", commands.NORM1000),
        ("google/gemma-4-31b-it:free", commands.NORM1000),
        ("google/gemini-3.8-flash", commands.NORM1000),  # upstream's own rule still holds
        ("anthropic/claude-haiku-5.5", commands.PIXELS),
        ("openai/gpt-6-luna", commands.PIXELS),
    ],
)
def test_where_a_model_points_is_read_the_way_it_writes_it(nvidia, model, space):
    assert openai_compatible.model_space(model) == space


def test_advice_names_this_apps_menu(nvidia):
    wrong = ProviderError("HTTP 401 from x: no", status=401)
    google = ProviderError("HTTP 400 from x: API key not valid", status=400)
    busy = ProviderError("HTTP 429 from x: slow down", status=429)

    assert api_brain.loop.next_step(wrong) == api_brain.loop.next_step(google) == api_brain.KEY_ADVICE
    assert "Wait a minute" in api_brain.loop.next_step(busy)
    assert api_brain.loop.next_step(ProviderError("HTTP 400 from x: bad picture", status=400)) is None
    assert "settings" in _http.model_not_found_hint("nvidia:m")


def test_a_model_that_cannot_see_is_explained_in_plain_words(nvidia):
    # What NVIDIA really answers, with status 200 and in the middle of the stream.
    blind = ProviderError(
        "nvidia error: Received multimodal data but multimodal processing is not enabled. Use --enable-multimodal "
        "flag to enable multimodal processing."
    )

    advice = api_brain.loop.next_step(blind)

    assert advice.startswith("This model can't see pictures") and "settings" in advice


@pytest.mark.parametrize(
    "reply",
    [
        "maybe\nclick 10 20\n</think>click 500 500\n",  # the opening tag was in the prompt
        "<think>\nclick 1 1\n</think>click 500 500\n",
        "<THINKING>click 1 1</Thinking>click 500 500\n<think>\npress return",
        "click 500 500\n",
    ],
)
def test_a_model_that_thinks_is_heard_out_before_anything_is_done(nvidia, monkeypatch, reply):
    async def stream(_self, _messages, **_options):
        for start in range(0, len(reply), 5):
            yield reply[start : start + 5]

    monkeypatch.setattr(openai_compatible.OpenAICompatibleProvider, "stream", stream)

    async def heard():
        return [text async for text in nvidia(MINIMAX).stream(ASKED)]

    assert "".join(asyncio.run(heard())) == "click 500 500\n"


@pytest.mark.parametrize("model", [SUPER, MINIMAX])
def test_a_model_that_stays_silent_is_not_waited_for_twice(nvidia, monkeypatch, model):
    waits = []

    async def stream(self, _messages, **_options):
        waits.append(_http.client(self.base_url).timeout.read)
        raise httpx.ReadTimeout("nothing came")
        yield

    monkeypatch.setattr(openai_compatible.OpenAICompatibleProvider, "stream", stream)

    async def heard():
        return [text async for text in nvidia(model).stream(ASKED)]

    with pytest.raises(ProviderError) as failed:
        asyncio.run(heard())
    assert waits == [api_brain.SILENT_S]
    assert blip_delay(failed.value) is None  # the brain would ask once more
    assert "too busy" in api_brain.loop.next_step(failed.value)


def test_another_address_keeps_its_own_patience(nvidia, monkeypatch):
    monkeypatch.setenv("FREEFALL_NVIDIA_BASE_URL", "http://127.0.0.1:9/v1")  # a NIM on this PC may need minutes
    waits = []

    async def stream(self, _messages, **_options):
        waits.append(_http.client(self.base_url).timeout.read)
        yield "wait 1"

    monkeypatch.setattr(openai_compatible.OpenAICompatibleProvider, "stream", stream)

    async def heard():
        return [text async for text in get_provider(f"nvidia:{SUPER}", load_config()).stream(ASKED)]

    assert asyncio.run(heard()) == ["wait 1"] and waits == [_http.LOCAL_TIMEOUT.read]
