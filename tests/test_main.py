"""What happens before the first window."""

import faulthandler
import logging
import sys
import threading

import pytest

from freefall_win import main, settings


@pytest.fixture
def start(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "log_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)


def test_freefall_starts_when_the_system_refuses_the_crash_log(start, monkeypatch, caplog):
    """Seen on macOS 15 with Python 3.13: the app ended there, before anybody could see why."""

    def refuse(**_options):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(faulthandler, "enable", refuse)
    with caplog.at_level(logging.INFO, "freefall_win"):
        main.keep_crash_reports()

    assert "Operation not permitted" in caplog.text and caplog.messages[-1] == "started"
