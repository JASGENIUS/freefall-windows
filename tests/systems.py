"""Tests that are about one system only."""

import pytest

from freefall_win.words import IS_MAC

on_windows = pytest.mark.skipif(IS_MAC, reason="about Windows")
