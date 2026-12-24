"""The models the services list. The answers are shaped as in their documentation; no service is asked."""

import json

import httpx
import pytest
from freefall import config

from freefall_win import api_brain, api_keys, model_lists
from freefall_win.api_providers import API_PROVIDERS
from freefall_win.model_lists import ListProblem, Model

KEY = "made-up-key-0123456789"
SEES = {"input_modalities": ["text", "image"], "output_modalities": ["text"]}
ANSWERS = {
    "openrouter": {
        "data": [
            {"id": "a/sees", "name": "A: Sees", "architecture": SEES, "supported_parameters": ["tools"]},
            {"id": "a/sees:batch", "name": "Batch", "architecture": SEES, "supported_parameters": ["tools"]},
            {"id": "a/no-tools", "name": "No tools", "architecture": SEES, "supported_parameters": []},
            {"id": "a/blind", "architecture": {"input_modalities": ["text"]}, "supported_parameters": ["tools"]},
        ]
    },
    "vercel": {
        "data": [
            {"id": "a/sees", "name": "A Sees", "type": "language", "tags": ["vision", "tool-use"]},
            {"id": "a/film", "name": "Film", "type": "video", "tags": ["vision", "tool-use"]},
        ]
    },
    "gemini": {
        "models": [
            {"name": "models/sees", "displayName": "Sees", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/some-embedding-1", "supportedGenerationMethods": ["embedContent"]},
            {"name": "models/some-image-1", "supportedGenerationMethods": ["generateContent"]},
        ]
    },
    "nvidia": {
        "data": [
            {"id": "sees"},
            {"id": "nvidia/embed-qa-4"},
            {"id": "nvidia/nvclip"},
            {"id": "nvidia/nemotron-3-ultra-550b-a55b"},  # cannot see pictures
            {"id": "google/gemma-3-12b-it"},  # still listed, no longer there
        ]
    },
    "openai": {"data": [{"id": "sees"}, {"id": "whisper-1"}, {"id": "gpt-6-realtime"}, {"id": "tts-1"}]},
    "anthropic": {
        "data": [
            {"id": "sees", "display_name": "Sees", "capabilities": {"image_input": {"supported": True}}},
            {"id": "blind", "display_name": "Blind", "capabilities": {"image_input": {"supported": False}}},
            {"id": "gone", "display_name": "Gone", "lifecycle": "retired"},
        ]
    },
    "deepseek": {
        "data": [
            {"id": "sees", "name": "Sees", "input_modalities": ["text", "image"]},
            {"id": "blind", "name": "Blind", "input_modalities": ["text"]},
        ]
    },
}
FOUND = {
    "openrouter": Model("a/sees", "A: Sees", True),
    "vercel": Model("a/sees", "A Sees", True),
    "gemini": Model("sees", "Sees", None),
    "nvidia": Model("sees", "sees", None),
    "openai": Model("sees", "sees", None),
    "anthropic": Model("sees", "Sees", True),
    "deepseek": Model("sees", "Sees", True),
}


@pytest.fixture
def web(monkeypatch):
    """Every service answers with what `answers` holds, and what it was asked is kept."""
    sent = []
    answers = {"status": 200, "body": b"{}"}

    def get(url, headers, _title):
        sent.append((url, headers))
        return answers["status"], answers["body"]

    monkeypatch.setattr(model_lists, "_get", get)
    monkeypatch.setattr(config, "CONFIG_PATHS", [])  # not the one this PC may have
    return sent, answers


@pytest.mark.parametrize("service", API_PROVIDERS)
def test_only_models_that_may_be_able_to_plan_are_listed(web, service):
    api_keys.save(service, KEY)
    web[1]["body"] = json.dumps(ANSWERS[service]).encode()

    assert model_lists.fetch(service) == (FOUND[service],)


@pytest.mark.parametrize("service", API_PROVIDERS)
def test_a_key_goes_to_its_own_service_only_and_only_where_the_list_is_not_public(web, service):
    for name in API_PROVIDERS:
        api_keys.save(name, f"{name}-{KEY}")
    web[1]["body"] = json.dumps(ANSWERS[service]).encode()

    model_lists.fetch(service)

    url, headers = web[0][0]
    keys = [value for value in headers.values() if KEY in value]
    public = service in ("openrouter", "nvidia", "vercel")
    assert keys == [] if public else [key.removeprefix("Bearer ") for key in keys] == [f"{service}-{KEY}"]
    where_it_plans = {**config.DEFAULT_BASE_URLS, "nvidia": api_brain.BASE_URL}[service]
    assert url.startswith(f"{where_it_plans}/models") and url.startswith("https://") and KEY not in url


@pytest.mark.parametrize("service", API_PROVIDERS)
@pytest.mark.parametrize("how", ["variable", "file", "broken file"])
def test_a_key_for_another_address_is_not_sent_to_the_usual_one(web, monkeypatch, tmp_path, service, how):
    api_keys.save(service, KEY)
    if how == "variable":
        monkeypatch.setenv(f"FREEFALL_{service.upper()}_BASE_URL", "https://proxy.example/v1")
    else:
        mine = f'[base_urls]\n{service} = "https://proxy.example/v1"\n'
        (tmp_path / "config.toml").write_text(mine if how == "file" else "= what?")
        monkeypatch.setattr(config, "CONFIG_PATHS", [tmp_path / "config.toml"])

    with pytest.raises(ListProblem, match="another address"):
        model_lists.fetch(service)
    assert web[0] == []


def test_without_a_key_nobody_is_asked(web):
    with pytest.raises(ListProblem, match="Add a key"):
        model_lists.fetch("gemini")
    assert web[0] == []


@pytest.mark.parametrize(
    ("status", "body", "said"),
    [
        (401, b"{}", "refused the key"),
        (400, b"{}", "refused the key"),
        (503, b"busy", "error 503"),
        (302, b"", "error 302"),
        (200, b"<html>", "not a list"),
        (200, b"[]", "not a list"),
        (200, b'{"models": 7}', "no model"),
        (200, b'{"models": [7, null, {"name": 3}, {"name": "models/--bad name"}]}', "no model"),
    ],
)
def test_an_answer_that_is_no_list_says_so_and_never_shows_the_key(web, status, body, said):
    api_keys.save("gemini", KEY)
    web[1].update(status=status, body=body)

    with pytest.raises(ListProblem, match=said) as caught:
        model_lists.fetch("gemini")
    assert KEY not in str(caught.value)


def through(monkeypatch, answer):
    """The real `_get`, with a stand-in for the network below it."""
    monkeypatch.undo()
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))


def test_a_redirect_is_not_followed_so_the_key_goes_nowhere_else(monkeypatch):
    asked = []

    def answer(request):
        asked.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://elsewhere.example/"}, stream=httpx.ByteStream(b""))

    through(monkeypatch, answer)

    assert model_lists._get("https://api.example/models", {"x-api-key": KEY}, "Example") == (302, b"")
    assert asked == ["api.example"]


def test_no_connection_and_an_endless_answer_are_problems_with_plain_words(monkeypatch):
    def down(_request):
        raise httpx.ConnectError(f"refused {KEY}")

    through(monkeypatch, down)
    with pytest.raises(ListProblem, match="could not reach Example") as caught:
        model_lists._get("https://api.example/models", {}, "Example")
    through(monkeypatch, lambda _request: httpx.Response(200, stream=httpx.ByteStream(b"x" * 2000)))
    monkeypatch.setattr(model_lists, "MAX_BYTES", 1000)
    with pytest.raises(ListProblem, match="too long"):
        model_lists._get("https://api.example/models", {}, "Example")
    assert KEY not in str(caught.value)


def test_a_service_that_sends_a_little_at_a_time_is_given_up_on(monkeypatch):
    class Drip(httpx.SyncByteStream):
        def __iter__(self):
            while True:
                yield b" "

    through(monkeypatch, lambda _request: httpx.Response(200, stream=Drip()))
    monkeypatch.setattr(model_lists, "WHOLE_LIST_S", 0.05)

    with pytest.raises(ListProblem, match="takes too long"):
        model_lists._get("https://api.example/models", {}, "Example")


def test_nothing_compressed_is_asked_for_or_unpacked(web):
    web[1]["body"] = json.dumps(ANSWERS["nvidia"]).encode()

    model_lists.fetch("nvidia")

    assert web[0][0][1]["accept-encoding"] == "identity"


def test_a_list_without_end_is_cut_and_one_odd_entry_does_not_spoil_it(web):
    entry = ANSWERS["openrouter"]["data"][0]
    odd = json.dumps(entry | {"id": "a/odd"})[:-1] + ', "context_length": 1e999}'
    many = [json.dumps(entry | {"id": f"a/{n}"}) for n in range(model_lists.MAX_MODELS + 50)]
    web[1]["body"] = f'{{"data": [{", ".join([odd, *many])}]}}'.encode()

    found = model_lists.fetch("openrouter")

    assert len(found) == model_lists.MAX_MODELS and found[-1].name.startswith("a/")


def test_a_title_is_one_line_of_characters_that_can_be_seen(web):
    title = "Good\u202e model\u200b\x07\n of   ours " + "x" * 200
    web[1]["body"] = json.dumps({"data": [{"id": "m", "name": title, "input_modalities": ["image"]}]}).encode()
    api_keys.save("deepseek", KEY)

    (model,) = model_lists.fetch("deepseek")

    assert model.title.startswith("Good model of ours xxx") and len(model.title) == model_lists.MAX_TITLE_CHARS


def test_suggestions_take_the_titles_of_the_service_and_leave_out_what_the_key_cannot_use():
    first, *_others = API_PROVIDERS["gemini"].models

    assert [model.name for model in model_lists.picks("gemini")] == list(API_PROVIDERS["gemini"].models)
    assert model_lists.picks("gemini", (Model("x", "X"), Model(first, "The First"))) == (Model(first, "The First"),)


@pytest.mark.parametrize("service", API_PROVIDERS)
def test_no_suggestion_would_be_taken_for_a_model_that_does_something_else(service):
    assert [name for name in API_PROVIDERS[service].models if model_lists.OTHER_WORK.search(name)] == []
