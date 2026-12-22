import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # windows are drawn in memory, never on the desktop


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def screen():
    from PySide6.QtCore import QRect

    return QRect(0, 0, 1920, 1080)
