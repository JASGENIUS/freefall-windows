"""Draws Freefall's windows without putting them on the screen: looks.py FOLDER. No key is read and nobody is asked."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QWidget

from freefall_win import api_keys, model_lists, protocol, settings
from freefall_win.system import desk

SCREEN = QRect(0, 0, 1440, 900)
NOT_SHOWN = Qt.WidgetAttribute.WA_DontShowOnScreen


def draw(out: Path, mode: Qt.ColorScheme) -> None:
    from freefall_win.ui.hud import Hud
    from freefall_win.ui.prompt_bar import PromptBar
    from freefall_win.ui.settings_window import SettingsWindow
    from freefall_win.ui.tray import Tray

    app = QApplication.instance()
    app.styleHints().setColorScheme(mode)
    app.processEvents()
    name = "dark" if mode == Qt.ColorScheme.Dark else "light"
    current = settings.Settings(planner="claude", mode=protocol.MODE_DRIVE, drive_consent=True)

    def save(window: QWidget, what: str) -> None:
        app.processEvents()
        window.grab().save(str(out / f"window-{what}-{name}.png"))

    window = SettingsWindow(2)
    window.setAttribute(NOT_SHOWN)
    window.show_settings(current)
    window.show()
    for row in range(window.pages.count()):
        page = window.pages.item(row).text().lower().replace(" ", "-")
        if page in ("general", "permissions", "pointer", "phone", "claude-code", "gemini"):
            window.pages.setCurrentRow(row)
            save(window, page)
    bar = PromptBar()
    bar.setAttribute(NOT_SHOWN)
    bar.show_settings(current)
    bar.show()
    save(bar, "ask")
    card = Hud()
    card.setAttribute(NOT_SHOWN)
    card.set_screen(SCREEN)
    card.show_busy("Thinking")
    card.show_step("sort my downloads by date")
    card.show_action("Clicking", 4)
    save(card, "card")
    menu = Tray(2)
    menu.show_settings(current)
    menu.menu.setAttribute(NOT_SHOWN)
    menu.menu.adjustSize()
    save(menu.menu, "menu")


def main() -> None:
    from freefall_win.ui import theme

    api_keys.source = lambda _name: ""
    model_lists.fetch = lambda _service: ()
    for call in ("take_foreground", "hide_from_capture", "set_click_through", "animations_on", "move_window"):
        setattr(desk, call, lambda *_a: False)
    app = QApplication([])
    theme.dress(app)
    print(app.platformName(), app.font().family())
    for mode in (Qt.ColorScheme.Light, Qt.ColorScheme.Dark):
        draw(Path(sys.argv[1]), mode)


if __name__ == "__main__":
    main()
