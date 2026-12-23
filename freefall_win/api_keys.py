"""API keys, kept in Windows Credential Manager for this Windows user.

A key is never written to the settings, a log or a command line. It goes to one place: the brain, while the
service it belongs to is the chosen planner (`brainproc.child_environment`)."""

from __future__ import annotations

import os
import re

from . import credentials
from .api_providers import API_PROVIDERS, owner_of

TARGET = "Freefall for Windows: {}"
SAVED = "saved"
FROM_WINDOWS = "environment"  # a variable the user set in Windows, such as GEMINI_API_KEY
KEY = re.compile(r"[\x21-\x7e]{16,512}")
NOT_A_KEY = "That does not look like a key. Copy the whole key again: one line, without spaces."


class KeyProblem(ValueError):
    """The key cannot be used or kept. The message is for the user and never holds the key."""


def _target(name: str) -> str:
    return TARGET.format(API_PROVIDERS[name].key_env)


def checked(name: str, typed: str) -> str:
    """The key in what the user typed or pasted. A key that belongs to another company is refused here, so that
    it is never sent to this one."""
    key = typed.strip()
    owner = owner_of(key)
    if owner is not None and owner.name != name:
        raise KeyProblem(f"That is a key for {owner.title}, not for {API_PROVIDERS[name].title}.")
    if KEY.fullmatch(key) is None:
        raise KeyProblem(NOT_A_KEY)
    return key


def save(name: str, typed: str) -> None:
    """Keep the key for this service. Raises KeyProblem."""
    key = checked(name, typed)
    try:
        credentials.save(_target(name), API_PROVIDERS[name].title, key, "The API key Freefall for Windows plans with")
    except credentials.CredentialError as exc:
        raise KeyProblem(f"Windows could not save the key: {exc}") from None


def remove(name: str) -> None:
    """Forget the saved key. Harmless when there is none. Raises KeyProblem."""
    try:
        credentials.remove(_target(name))
    except credentials.CredentialError as exc:
        raise KeyProblem(f"Windows could not remove the key: {exc}") from None


def look_up(name: str) -> tuple[str, str]:
    """(the key, where it is from). A saved key comes before a variable. Two empty strings when there is none."""
    for key, source in (
        (credentials.read(_target(name)), SAVED),
        (os.environ.get(API_PROVIDERS[name].key_env, ""), FROM_WINDOWS),
    ):
        try:
            return checked(name, key), source
        except KeyProblem:
            continue
    return "", ""


def source(name: str) -> str:
    """Where the key for this service is from: SAVED, FROM_WINDOWS, or empty when there is none."""
    return look_up(name)[1]
