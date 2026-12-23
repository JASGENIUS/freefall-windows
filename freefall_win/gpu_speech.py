"""A bigger speech model, on the graphics card.

Upstream runs its speech models on the processor. Its best one, Whisper large
v3 turbo, takes several seconds a sentence there, and the small one that is
fast enough mishears short commands ("stop" as "Stalk"). On a graphics card the
big one takes about half a second a sentence.

This adds that model to upstream's table and teaches upstream's loader to put
it on the card. It needs the `onnxruntime-directml` package in place of
`onnxruntime` (DirectML: any graphics card Windows can use).

The files come from the repository and the revision upstream pins for its own
whisper:turbo. Only the number format differs: 16-bit floats, which a graphics
card runs, where upstream's 8-bit files are for processors. The three small
files are the same ones, with upstream's hashes; the two model files' hashes
were taken from that revision.
"""

from __future__ import annotations

import functools
import importlib.metadata
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import name_hint

log = logging.getLogger("freefall_win")

SPEC = "whisper:turbo-gpu"
SPARE = "whisper:small"  # what to use when the graphics card cannot do it
FOLDER = "whisper-large-v3-turbo-fp16"
REPO = "onnx-community/whisper-large-v3-turbo"
REVISION = "360ebcde2559d60bb474678be3c1de9ef347d01a"
VARIANT = "fp16"
PROVIDER = "DmlExecutionProvider"
CARD_THREADS = 1  # of the processor. The card does the work, and more made a sentence no faster
RUNTIMES = ("onnxruntime", "onnxruntime-directml")  # either one is the speech runtime
NO_CARD = (
    "Speech on the graphics card needs the onnxruntime-directml package in place of onnxruntime. "
    'Install it, or set "speech_model" to "whisper:small" in settings.json.'
)
NOT_DOWNLOADED = (
    "The speech model for the graphics card is not downloaded (1.6 GB). The README says how, "
    'or set "speech_model" to "whisper:small" in settings.json.'
)
WALK_DEPTH = 3  # how deep inside the loaded model its sessions are looked for
_registering = threading.Lock()
# saved name: (name in the repository, bytes, sha256)
FILES = {
    "config.json": ("config.json", 1332, "35cd83669f75bc2867f3b3a4461850392d5e308cd6ea951c3700539883c28df1"),
    "vocab.json": ("vocab.json", 1036558, "e2aa043ef015641d363d8288e7c241c85e36a5c761fb303598e0710233344387"),
    "added_tokens.json": (
        "added_tokens.json",
        34648,
        "3c51f66c4c21f9e126970078f11ae77a78c74aee8df606ee9daba86e467108e0",
    ),
    "encoder_model_fp16.onnx": (
        "onnx/encoder_model_fp16.onnx",
        1274342603,
        "fdadc70836e6b028fd5e580417c312208dad073d2d01e509e2d127c1373399d8",
    ),
    "decoder_model_merged_fp16.onnx": (
        "onnx/decoder_model_merged_fp16.onnx",
        344227339,
        "fdf10afca73a0c7bf87286cfb96cf7028a9edbc9bb02512509a526f95b126c9d",
    ),
}


def _has(package: str) -> bool:
    """Whether a package is installed whole: pip and uv write INSTALLER after its files."""
    try:
        return bool(importlib.metadata.distribution(package).read_text("INSTALLER"))
    except importlib.metadata.PackageNotFoundError:
        return False


def runtime_available() -> bool:
    """Upstream's check, with the graphics card build of the runtime counted as the runtime."""
    return _has("onnx-asr") and _has("numpy") and any(_has(name) for name in RUNTIMES)


@functools.cache
def card_available() -> bool:
    """Whether the installed runtime can use a graphics card."""
    try:
        import onnxruntime
    except ImportError:
        return False
    return PROVIDER in onnxruntime.get_available_providers()


def providers_in_use(model: Any, depth: int = WALK_DEPTH) -> list[str]:
    """What each session inside a loaded model really runs on, first choice first."""
    if callable(getattr(model, "get_providers", None)):
        return [str(model.get_providers()[0])]
    if depth == 0 or not hasattr(model, "__dict__"):
        return []
    return [name for part in vars(model).values() for name in providers_in_use(part, depth - 1)]


def _check_on_the_card(model: Any) -> None:
    """The runtime quietly loads a model on the processor when the card refuses it. There the
    big model takes seconds a sentence, so that counts as a failure and the caller falls back."""
    used = providers_in_use(model)
    if any(name != PROVIDER for name in used):
        raise RuntimeError(f"the graphics card did not take the speech model (it runs on {sorted(set(used))})")
    if not used:
        log.warning("speech: cannot tell whether the model is on the graphics card")


def _session_options(onnxruntime: Any, threads: int) -> Any:
    """How the runtime runs a model. Left alone it starts a thread per core for each part of the model, and they spin
    at full speed between two bits of work and for seconds after. On a 20-thread laptop that was 137 threads and 55 s of
    processor time at each start, and slowed the whole PC. Without the spinning the models load and answer no slower."""
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = threads
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return options


def _quiet_model(upstream: Any, base: type, language: str) -> type:
    """Upstream's model class, which leaves the processor alone while it waits and knows the graphics card.
    Everything else about loading a model is as upstream does it."""

    class QuietModel(base):  # type: ignore[misc, valid-type]
        def __init__(self, spec: str) -> None:
            import numpy
            import onnx_asr
            import onnxruntime

            entry, on_card = upstream.MODELS[spec], spec == SPEC
            threads = CARD_THREADS if on_card else min(upstream.THREADS, os.cpu_count() or 1)
            spoken = language if on_card else entry.languages and upstream.language(entry.languages)
            self.np, self.spec = numpy, spec
            self.options = {"language": spoken} if spoken else {}
            self.asr = onnx_asr.load_model(
                entry.kind,
                str(upstream.model_dir(spec)),
                quantization=entry.variant,
                sess_options=_session_options(onnxruntime, threads),
                providers=[PROVIDER, "CPUExecutionProvider"] if on_card else ["CPUExecutionProvider"],
            )
            if on_card:
                _check_on_the_card(self.asr)
                name_hint.add_to(getattr(self.asr, "asr", None))

    return QuietModel


def register(upstream: Any, language: str) -> None:
    """Add the graphics card model to upstream's speech module. Safe to call again."""
    with _registering:
        if not getattr(upstream, "_freefall_win_card", False):
            _register(upstream, language)


def _register(upstream: Any, language: str) -> None:
    upstream.MODELS[SPEC] = upstream.LocalModel(FOLDER, REPO, REVISION, dict(FILES), "whisper", VARIANT, (language,))
    upstream.runtime_available = runtime_available
    problem_without_card: Callable[[str], str | None] = upstream.problem

    def problem(spec: str) -> str | None:
        why = problem_without_card(spec)
        if spec != SPEC:
            return why
        if why is None:
            return None if card_available() else NO_CARD
        # Upstream's advice names a command of its own, which does not know this model.
        runs = upstream.python_supported() and runtime_available()
        return NOT_DOWNLOADED if runs and not upstream.installed(spec) else why

    upstream.problem = problem
    upstream.Model = _quiet_model(upstream, upstream.Model, language)
    upstream._freefall_win_card = True


def install(upstream: Any, language: str = "en", progress: Callable[[float], None] = lambda _: None) -> Path:
    """Download the model (1.6 GB) with upstream's downloader, which checks every file's hash."""
    register(upstream, language)
    return Path(upstream.install(SPEC, progress))
