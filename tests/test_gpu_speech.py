"""The graphics card speech model: how it is added to upstream's speech module."""

from __future__ import annotations

import importlib.metadata
import sys
import types
from pathlib import Path

import pytest

from freefall_win import gpu_speech


class FakeBase:
    """Stands in for upstream's Model: records which spec it loaded on the processor."""

    def __init__(self, spec: str) -> None:
        self.spec, self.loaded_by = spec, "upstream"


def fake_upstream(problems: dict[str, str] | None = None) -> types.SimpleNamespace:
    upstream = types.SimpleNamespace(
        MODELS={"whisper:small": object()},
        LocalModel=lambda *fields: types.SimpleNamespace(
            folder=fields[0],
            repo=fields[1],
            revision=fields[2],
            files=fields[3],
            kind=fields[4],
            variant=fields[5],
            languages=fields[6],
        ),
        Model=FakeBase,
        installs=[],
    )
    upstream.problem = lambda spec: (problems or {}).get(spec)
    upstream.runtime_available = lambda: False
    upstream.python_supported = lambda: True
    upstream.installed = lambda spec: (problems or {}).get(spec) != "not downloaded"
    upstream.model_dir = lambda spec: Path("models") / upstream.MODELS[spec].folder

    def install(spec: str, progress: object) -> Path:
        upstream.installs.append(spec)
        return upstream.model_dir(spec)

    upstream.install = install
    return upstream


@pytest.fixture
def card(monkeypatch):
    """Say whether the runtime can use a graphics card."""

    def set_to(there: bool) -> None:
        monkeypatch.setattr(gpu_speech, "card_available", lambda: there)

    return set_to


def test_register_adds_the_model_from_the_revision_upstream_pins():
    upstream = fake_upstream()

    gpu_speech.register(upstream, "en")

    entry = upstream.MODELS[gpu_speech.SPEC]
    assert (entry.repo, entry.revision, entry.kind, entry.variant) == (
        gpu_speech.REPO,
        gpu_speech.REVISION,
        "whisper",
        "fp16",
    )
    assert entry.languages == ("en",) and set(entry.files) == set(gpu_speech.FILES)
    assert "whisper:small" in upstream.MODELS


def test_the_small_files_are_the_ones_upstream_already_checks():
    from freefall.audio import local_speech

    turbo = local_speech.MODELS["whisper:turbo"]
    assert (turbo.repo, turbo.revision) == (gpu_speech.REPO, gpu_speech.REVISION)
    for name in ("config.json", "vocab.json", "added_tokens.json"):
        assert gpu_speech.FILES[name] == turbo.files[name]
    for _remote, size, sha in gpu_speech.FILES.values():
        assert size > 0 and len(sha) == 64


def test_register_twice_changes_nothing_more():
    upstream = fake_upstream()
    gpu_speech.register(upstream, "en")
    model, problem = upstream.Model, upstream.problem

    gpu_speech.register(upstream, "en")

    assert upstream.Model is model and upstream.problem is problem


def test_without_a_card_runtime_the_model_says_what_to_install(card):
    upstream = fake_upstream()
    gpu_speech.register(upstream, "en")

    card(False)
    assert upstream.problem(gpu_speech.SPEC) == gpu_speech.NO_CARD
    assert upstream.problem("whisper:small") is None
    card(True)
    assert upstream.problem(gpu_speech.SPEC) is None


def test_upstreams_own_reason_comes_first(card, monkeypatch):
    upstream = fake_upstream({gpu_speech.SPEC: "this Python is too old"})
    gpu_speech.register(upstream, "en")
    card(False)

    assert upstream.problem(gpu_speech.SPEC) == "this Python is too old"


def test_a_missing_model_is_explained_without_upstreams_command(card, monkeypatch):
    upstream = fake_upstream({gpu_speech.SPEC: "not downloaded", "whisper:small": "not downloaded"})
    monkeypatch.setattr(gpu_speech, "runtime_available", lambda: True)
    gpu_speech.register(upstream, "en")
    card(True)

    assert upstream.problem(gpu_speech.SPEC) == gpu_speech.NOT_DOWNLOADED
    assert upstream.problem("whisper:small") == "not downloaded"


def test_other_models_still_load_the_way_upstream_loads_them():
    upstream = fake_upstream()
    gpu_speech.register(upstream, "en")

    assert upstream.Model("whisper:small").loaded_by == "upstream"


def test_the_card_model_is_loaded_onto_the_card_in_the_set_language(monkeypatch):
    upstream = fake_upstream()
    gpu_speech.register(upstream, "en")
    loads: list[tuple] = []

    def load_model(kind, folder, **how):
        loads.append((kind, folder, how["quantization"], how["providers"]))
        return "the model"

    monkeypatch.setitem(sys.modules, "onnx_asr", types.SimpleNamespace(load_model=load_model))
    monkeypatch.setitem(
        sys.modules, "onnxruntime", types.SimpleNamespace(SessionOptions=lambda: types.SimpleNamespace())
    )

    model = upstream.Model(gpu_speech.SPEC)

    assert loads == [
        ("whisper", str(Path("models") / gpu_speech.FOLDER), "fp16", [gpu_speech.PROVIDER, "CPUExecutionProvider"])
    ]
    assert (model.asr, model.spec, model.options) == ("the model", gpu_speech.SPEC, {"language": "en"})


@pytest.mark.parametrize(
    ("installed", "expected"),
    [
        ({"onnx-asr", "numpy", "onnxruntime"}, True),
        ({"onnx-asr", "numpy", "onnxruntime-directml"}, True),
        ({"onnx-asr", "numpy"}, False),
        ({"numpy", "onnxruntime-directml"}, False),
    ],
)
def test_either_build_of_the_runtime_counts(monkeypatch, installed, expected):
    def distribution(name: str):
        if name not in installed:
            raise importlib.metadata.PackageNotFoundError(name)
        return types.SimpleNamespace(read_text=lambda _file: "uv")

    monkeypatch.setattr(gpu_speech.importlib.metadata, "distribution", distribution)

    assert gpu_speech.runtime_available() is expected


def test_a_half_installed_package_does_not_count(monkeypatch):
    monkeypatch.setattr(
        gpu_speech.importlib.metadata, "distribution", lambda _n: types.SimpleNamespace(read_text=lambda _f: None)
    )

    assert gpu_speech.runtime_available() is False


def test_card_available_reads_the_runtimes_providers(monkeypatch):
    for providers, expected in (
        (["CPUExecutionProvider"], False),
        ([gpu_speech.PROVIDER, "CPUExecutionProvider"], True),
    ):
        gpu_speech.card_available.cache_clear()
        monkeypatch.setitem(
            sys.modules, "onnxruntime", types.SimpleNamespace(get_available_providers=lambda p=providers: p)
        )
        assert gpu_speech.card_available() is expected
    gpu_speech.card_available.cache_clear()


def test_install_uses_upstreams_checked_download():
    upstream = fake_upstream()

    folder = gpu_speech.install(upstream)

    assert upstream.installs == [gpu_speech.SPEC] and folder == Path("models") / gpu_speech.FOLDER


class Session:
    def __init__(self, *providers: str) -> None:
        self.providers = list(providers)

    def get_providers(self) -> list[str]:
        return self.providers


def loaded(*sessions: Session) -> types.SimpleNamespace:
    """A loaded model the way the speech library builds one: sessions a level or two inside."""
    inner = types.SimpleNamespace(**{f"_part{i}": s for i, s in enumerate(sessions)}, _vocab={"a": 1})
    return types.SimpleNamespace(asr=inner, resampler=None)


def test_a_model_on_the_card_passes_the_check():
    model = loaded(Session(gpu_speech.PROVIDER, "CPUExecutionProvider"), Session(gpu_speech.PROVIDER))

    assert gpu_speech.providers_in_use(model) == [gpu_speech.PROVIDER, gpu_speech.PROVIDER]
    gpu_speech._check_on_the_card(model)


def test_a_model_the_runtime_quietly_put_on_the_processor_is_a_failure():
    model = loaded(Session(gpu_speech.PROVIDER, "CPUExecutionProvider"), Session("CPUExecutionProvider"))

    with pytest.raises(RuntimeError, match="graphics card did not take"):
        gpu_speech._check_on_the_card(model)


def test_a_model_with_no_sessions_to_look_at_is_let_through_with_a_warning(caplog):
    with caplog.at_level("WARNING", logger="freefall_win"):
        gpu_speech._check_on_the_card("the model")

    assert "cannot tell" in caplog.text


def test_registering_from_several_threads_wraps_upstream_once():
    import threading

    upstream = fake_upstream()
    threads = [threading.Thread(target=gpu_speech.register, args=(upstream, "en")) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert upstream.Model.__mro__.count(FakeBase) == 1 and len(upstream.Model.__mro__) == 3
