"""Render the windows to PNG files so their look can be checked without a desktop. Usage: render_ui.py FOLDER [dark]

With QT_QPA_PLATFORM=offscreen nothing shows on screen; QT_QPA_FONTDIR=C:\\Windows\\Fonts then supplies the fonts.
"""

import sys
import time
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from freefall_win import api_keys, model_lists, phone_link, protocol, settings, win32
from freefall_win.phone_link import LinkState
from freefall_win.report import key_question
from freefall_win.ui import theme
from freefall_win.ui.agent_cursor import AgentCursor
from freefall_win.ui.hud import Hud
from freefall_win.ui.key_dialog import key_dialog
from freefall_win.ui.listening_pill import AWAKE, HEARING, IDLE, ListeningPill
from freefall_win.ui.prompt_bar import PromptBar
from freefall_win.ui.settings_window import SettingsWindow
from freefall_win.ui.tray import Tray
from freefall_win.ui.widgets import canopy_picture

SCALE = 2
DESKS = ("#DDE3EA", "#23272E")  # a light and a dark app behind the panels
GAP = 14
SCREEN = QRect(0, 0, 1920, 1080)
ACTING = settings.Settings(planner="claude", mode=protocol.MODE_DRIVE, drive_consent=True)

out = Path(sys.argv[1])
dark = "dark" in sys.argv[2:]
app = QApplication([])
theme.shade = lambda: theme.NIGHT if dark else theme.DAY
theme.dress(app)
win32.animations_on = lambda: False
win32.IS_WINDOWS = False  # drawing the bar must not take the focus from what the user is doing
# Made up: no real key is looked at, and no service is asked for anything.
api_keys.source = lambda _name: api_keys.SAVED
MODELS = (("Claude Haiku 5.5", "anthropic/claude-haiku-5.5"), ("Gemini 3.8 Flash", "google/gemini-3.8-flash"))
model_lists.fetch = lambda _service: tuple(model_lists.Model(name, title) for title, name in MODELS)


def picture(widget: QWidget) -> QPixmap:
    app.processEvents()
    pixmap = QPixmap(widget.size() * SCALE)
    pixmap.setDevicePixelRatio(SCALE)
    pixmap.fill(Qt.GlobalColor.transparent)
    widget.render(pixmap)
    return pixmap


def sheet(name: str, pictures: list[QPixmap], columns: int = 2) -> None:
    """The pictures side by side, each hanging from the top of a desk."""
    sizes = [pixmap.deviceIndependentSize() for pixmap in pictures]
    wide, high = max(s.width() for s in sizes) + 40, max(s.height() for s in sizes) + 30
    rows = -(-len(pictures) // columns)
    canvas = QPixmap(int((wide + GAP) * columns + GAP) * SCALE, int((high + GAP) * rows + GAP) * SCALE)
    canvas.setDevicePixelRatio(SCALE)
    canvas.fill(QColor(theme.WHITE))
    painter = QPainter(canvas)
    for n, (pixmap, size) in enumerate(zip(pictures, sizes, strict=True)):
        x, y = GAP + n % columns * (wide + GAP), GAP + n // columns * (high + GAP)
        painter.fillRect(int(x), int(y), int(wide), int(high), QColor(DESKS[(n + n // columns) % 2]))
        painter.drawPixmap(int(x + (wide - size.width()) / 2), int(y), pixmap)
    painter.end()
    canvas.save(str(out / f"{name}.png"))


def cards() -> list[QPixmap]:
    bar = PromptBar()
    bar.show_settings(ACTING)
    bar.open(SCREEN)
    taken = [picture(bar)]
    bar.show_settings(settings.Settings())
    bar.field.setText("Sort my downloads by date")
    taken.append(picture(bar))
    hud = Hud()
    hud.set_screen(SCREEN)
    hud.show_busy("Thinking")
    hud.show_step("sort my downloads by date")
    hud.show_action("Clicking", 4)
    taken.append(picture(hud))
    hud.show_confirm("c1", "Send the email to Dana with the October invoice attached.", 60)
    taken.append(picture(hud))
    hud.clear()
    hud.show_result("Done", "Your Downloads folder is sorted by date. The newest file is holiday-photos.zip.", "done")
    taken.append(picture(hud))
    hud.clear()
    hud.show_result("Problem", "Codex error: You have hit your usage limit. Try again at 7:58 PM.", "error")
    taken.append(picture(hud))
    hud.clear()
    hud.show_busy("Paused")
    hud.show_step("Waiting for you to finish. It carries on by itself.")
    taken.append(picture(hud))
    hud.show_listening()
    taken.append(picture(hud))
    return taken


def small_ones() -> list[QPixmap]:
    taken = []
    for state in (IDLE, HEARING, AWAKE):
        pill = ListeningPill()
        pill.show_state(state, "freefall")
        pill.present(SCREEN)
        taken.append(picture(pill))
    for shape, colour in (
        ("parachute", "white"),
        ("parachute", "orange"),
        ("parachute", "black"),
        ("arrow", "white"),
        ("dot", "red"),
    ):
        cursor = AgentCursor()
        cursor.wear(shape, colour)
        cursor.say("Typing")
        cursor.tip = (100.0, 100.0)
        taken.append(picture(cursor))
    return taken + [canopy_picture(size) for size in (16, 20, 32, 64)]


def windows() -> None:
    window = SettingsWindow(2)
    code = f"https://my-pc.example.ts.net:8720/#{'made-up-' * 5}key"
    window.phone.show_link(LinkState(phone_link.OPEN, code, 8720))
    for page in ("general", "pointer", "phone", "claude", "openrouter", "codex"):
        window.show_settings(ACTING.with_(phone=True))
        window.open(page, SCREEN)
        time.sleep(0.2)  # the list comes from a thread
        picture(window).save(str(out / f"settings-{page}.png"))
    for name in ("gemini", "nvidia"):
        dialog = key_dialog("Key", key_question(name, "saved" if name == "nvidia" else ""))
        dialog.setTextValue("made-up-key-0123456789")
        dialog.show()
        picture(dialog).save(str(out / f"key-{name}.png"))


def menu() -> None:
    tray = Tray(2)
    tray.show_settings(ACTING)
    tray.menu.setActiveAction(tray.settings_action)
    tray.menu.adjustSize()
    picture(tray.menu).save(str(out / "tray.png"))


shown = cards()
sheet("cards", shown)
sheet("windows", [shown[0], shown[2], shown[3], shown[4]])  # docs/windows.png
sheet("small", small_ones(), 4)
windows()
menu()
