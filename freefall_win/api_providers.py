"""The services Freefall can plan with through an API key: who they are, what they cost, which models see pictures."""

from __future__ import annotations

import re
from dataclasses import dataclass

# "gemini-4-hydrogen", "anthropic/claude-haiku-5.5", "google/gemma-4-31b-it:free". Nothing else may reach a command
# line or a web address.
MODEL_NAME = re.compile(r"~?[A-Za-z0-9][A-Za-z0-9._:\-]*(?:/[A-Za-z0-9][A-Za-z0-9._:\-]*){0,2}")
MAX_MODEL_CHARS = 128


@dataclass(frozen=True)
class ApiProvider:
    """One service. `name` is also what the brain calls it."""

    name: str
    title: str
    recipient: str  # who receives the screen, in the words shown to the user
    terms: str  # what it costs and what becomes of what is sent, in the words shown to the user
    key_env: str  # the variable the brain reads the key from
    key_page: str
    models: tuple[str, ...]  # models that see pictures. The first is the default
    key_starts: tuple[str, ...] = ()  # how its keys begin, when nobody else's begin that way

    @property
    def default_model(self) -> str:
        return self.models[0]


def _billed(company: str, plan: str = "") -> str:
    return f"Requests are billed to your {company} API account.{f' {plan} does not cover them.' if plan else ''}"


API_PROVIDERS = {
    provider.name: provider
    for provider in (
        ApiProvider(
            "openrouter",
            "OpenRouter",
            "OpenRouter, which passes them on to whoever runs the model you picked",
            "Requests are billed to your OpenRouter account. Models that end in :free cost nothing, but whoever runs "
            "them may keep what you send.",
            "OPENROUTER_API_KEY",
            "https://openrouter.ai/settings/keys",
            (
                "anthropic/claude-haiku-5.5",
                "openai/gpt-6-luna",
                "google/gemini-3.8-flash",
                "minimax/minimax-m3.1-flash",
                "nvidia/nemotron-3.5-super-vl:free",
                "google/gemma-4-31b-it:free",
            ),
            ("sk-or-",),
        ),
        ApiProvider(
            "gemini",
            "Gemini",
            "Google, through the Gemini API",
            "With a free key, Google uses what you send to improve its products and people may read it. Google asks "
            "you not to send anything sensitive, confidential or personal that way. With billing turned on, it does "
            "not use what you send to improve its products.",
            "GEMINI_API_KEY",
            "https://aistudio.google.com/apikey",
            ("gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-helium"),
            ("AIza", "AQ."),
        ),
        ApiProvider(
            "nvidia",
            "NVIDIA NIM",
            "NVIDIA, through its API catalog",
            "NVIDIA offers these keys for trying models out, not for production. Its terms say not to send "
            "confidential or personal information. It may store what you send and use it to improve its products.",
            "NVIDIA_API_KEY",
            "https://build.nvidia.com/settings/api-keys",
            ("nvidia/nemotron-3.5-super-vl-120b-a12b", "minimaxai/minimax-m3.1-flash"),
            ("nvapi-",),
        ),
        ApiProvider(
            "openai",
            "OpenAI API",
            "OpenAI, through its API",
            _billed("OpenAI", "A ChatGPT plan"),
            "OPENAI_API_KEY",
            "https://platform.openai.com/api-keys",
            ("gpt-6-luna",),
            ("sk-proj-", "sk-svcacct-"),
        ),
        ApiProvider(
            "anthropic",
            "Claude API",
            "Anthropic, through its API",
            _billed("Anthropic", "A Claude plan"),
            "ANTHROPIC_API_KEY",
            "https://platform.claude.com/settings/keys",
            ("claude-haiku-5-5", "claude-sonnet-5-6"),
            ("sk-ant-",),
        ),
        ApiProvider(
            "deepseek",
            "DeepSeek",
            "DeepSeek, through its API",
            _billed("DeepSeek"),
            "DEEPSEEK_API_KEY",
            "https://platform.deepseek.com/api_keys",
            ("deepseek-flash",),
        ),
        ApiProvider(
            "vercel",
            "Vercel AI",
            "Vercel, whose AI Gateway passes them on to whoever runs the model you picked",
            _billed("Vercel"),
            "AI_GATEWAY_API_KEY",
            "https://vercel.com/docs/ai-gateway/authentication",
            ("anthropic/claude-haiku-5.5", "openai/gpt-6-luna", "google/gemini-3.8-flash"),
            ("vck_",),
        ),
    )
}


def is_model_name(text: object) -> bool:
    if not isinstance(text, str) or len(text) > MAX_MODEL_CHARS or looks_like_key(text):
        return False
    return MODEL_NAME.fullmatch(text) is not None


def looks_like_key(text: str) -> bool:
    """A key in the wrong field must not be saved, or sent, as the name of a model."""
    return text.startswith("sk-") or owner_of(text) is not None


def owner_of(key: str) -> ApiProvider | None:
    """Whose key this is, when its beginning says so."""
    return next((p for p in API_PROVIDERS.values() if p.key_starts and key.startswith(p.key_starts)), None)
