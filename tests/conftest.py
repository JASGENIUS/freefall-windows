import os
import sys
from types import SimpleNamespace

import pytest

from freefall_win import credentials as safe
from freefall_win import model_lists, tailnet, updates
from freefall_win.api_providers import API_PROVIDERS
from freefall_win.system import desk
from freefall_win.words import IS_MAC

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # windows are drawn in memory, never on the desktop


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def screen():
    from PySide6.QtCore import QRect

    return QRect(0, 0, 1920, 1080)


@pytest.fixture(autouse=True)
def no_real_folders(monkeypatch, tmp_path):
    """On a Mac Freefall's folders are under the user's, whatever a test says about APPDATA. No test finds the real ones."""
    if IS_MAC:
        monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture(autouse=True)
def no_updates(monkeypatch, tmp_path):
    """No test asks GitHub anything, runs uv or writes in this PC's folder for updates."""

    def refuse(*_args):
        raise AssertionError("a test tried to reach GitHub or uv")

    monkeypatch.setattr(updates, "_ask", refuse)
    monkeypatch.setattr(updates, "find_uv", refuse)
    monkeypatch.setattr(updates, "folder", lambda: tmp_path / "updates")
    monkeypatch.setattr(updates, "log_path", lambda: tmp_path / "logs" / "update.log")


@pytest.fixture(autouse=True)
def no_tailscale(monkeypatch):
    """No test asks this PC's Tailscale anything, or opens a way into the PC."""

    def refuse():
        raise tailnet.TailnetProblem(tailnet.MISSING, tailnet.DOWNLOAD)

    monkeypatch.setattr(tailnet, "program", refuse)


@pytest.fixture(autouse=True)
def no_animations(monkeypatch):
    """A panel is where it belongs at once."""
    monkeypatch.setattr(desk, "animations_on", lambda: False)


@pytest.fixture(autouse=True)
def no_lists(monkeypatch):
    """No test asks a real service for its models."""

    def refuse(url, *_args):
        raise AssertionError(f"a test tried to reach {url}")

    monkeypatch.setattr(model_lists, "_get", refuse)


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    """Stands in for Windows Credential Manager and the Mac's keychain, by target name. No test sees the real keys."""
    store: dict[str, str] = {}
    for provider in API_PROVIDERS.values():
        monkeypatch.delenv(provider.key_env, raising=False)
    if IS_MAC:
        monkeypatch.setattr(safe, "_save_on_mac", lambda target, _user, secret, _why: store.update({target: secret}))
        monkeypatch.setattr(safe, "_remove_on_mac", lambda target: store.pop(target, None))
        monkeypatch.setattr(safe, "_read_on_mac", lambda target: store.get(target, ""))
        monkeypatch.setattr(safe, "is_there", lambda target: target in store)
        return store

    def missing(call):
        import pywintypes

        raise pywintypes.error(1168, call, "Element not found.")

    def read(target, _type, _flags):
        return {"CredentialBlob": store[target].encode("utf-16-le")} if target in store else missing("CredRead")

    def delete(target, _type, _flags):
        return store.pop(target) if target in store else missing("CredDelete")

    stand_in = SimpleNamespace(
        CRED_TYPE_GENERIC=1,
        CRED_PERSIST_LOCAL_MACHINE=2,
        CredRead=read,
        CredWrite=lambda credential, _flags: store.update({credential["TargetName"]: credential["CredentialBlob"]}),
        CredDelete=delete,
    )
    monkeypatch.setitem(sys.modules, "win32cred", stand_in)
    return store
