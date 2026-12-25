"""Draws Freefall's windows without putting them on the screen: looks.py FOLDER. No key is read and nobody is asked."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from freefall_win import api_keys, model_lists, protocol, settings
from freefall_win.system import desk

SCREEN = QRect(0, 0, 1440, 900)
MACBOOK, NOTCH = QRect(0, 33, 1512, 949), (663.5, 0.0, 185.0, 32.0)  # measured on one with a 14 inch screen
SEEN = QRect(376, 0, 760, 260)  # the part of that screen in the pictures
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


def draw_in_notch(out: Path) -> None:
    """The same windows on a MacBook, wherever this runs: the notch is made up."""
    from freefall_win.ui import listening_pill, notch
    from freefall_win.ui.hud import Hud
    from freefall_win.ui.prompt_bar import PromptBar

    app = QApplication.instance()
    desk.notches = lambda: [NOTCH]
    shape = notch.Shape.shared()
    shape.setAttribute(NOT_SHOWN)

    def save(window: QWidget, what: str) -> None:
        app.processEvents()
        picture = QPixmap(SEEN.size() * 2)
        picture.setDevicePixelRatio(2)
        picture.fill(QColor("#9AA7AD"))
        painter = QPainter(picture)
        painter.fillRect(0, 0, SEEN.width(), 33, QColor("#C4CCD0"))
        for each in (shape, window):
            painter.drawPixmap(each.pos() - SEEN.topLeft(), each.grab())
        painter.end()
        picture.save(str(out / f"notch-{what}.png"))
        window.hide()

    current = settings.Settings(planner="claude", mode=protocol.MODE_DRIVE, drive_consent=True)
    bar, card, sign = PromptBar(), Hud(), listening_pill.ListeningPill()
    for window in (bar, card, sign):
        window.setAttribute(NOT_SHOWN)
    bar.show_settings(current)
    bar.open(MACBOOK)
    save(bar, "ask")
    bar.open(MACBOOK)
    bar.field.setText("sort my downloads by date")
    save(bar, "typed")
    card.set_screen(MACBOOK)
    card.show_busy("Thinking")
    card.show_step("sort my downloads by date")
    save(card, "first-task")
    card._told()
    card.show_busy("Thinking")
    card.show_action("Clicking", 3)
    save(card, "working")
    card.show_busy("Paused")
    card.show_step("You are using the mouse. Freefall goes on when you stop.")
    save(card, "paused")
    card.show_listening()
    save(card, "talking")
    card.show_confirm("c", "Move 14 files from Downloads to the Trash", 42)
    save(card, "question")
    card.show_result("Done", "Your downloads are sorted by date. The newest is a PDF from this morning.", "done")
    save(card, "done")
    card.show_result("Not allowed yet", "macOS does not let Freefall see the screen yet.", "wait")
    save(card, "long-title")
    card.clear()
    card.show_result("Stopped", "", "idle")
    save(card, "stopped")
    for state in (listening_pill.IDLE, listening_pill.AWAKE, listening_pill.MISSED):
        sign.show_state(state, "freefall")
        sign.present(MACBOOK)
        save(sign, f"listening-{state}")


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
    draw_in_notch(Path(sys.argv[1]))


if __name__ == "__main__":
    main()
