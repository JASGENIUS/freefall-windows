"""Render the windows to PNG files so their look can be checked without a desktop.

With QT_QPA_PLATFORM=offscreen nothing shows on screen; QT_QPA_FONTDIR=C:\\Windows\\Fonts then supplies the fonts.
"""

import sys
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from freefall_win import protocol, settings
from freefall_win.report import key_question
from freefall_win.ui.hud import Hud
from freefall_win.ui.key_dialog import key_dialog
from freefall_win.ui.prompt_bar import PromptBar

out = Path(sys.argv[1])
app = QApplication([])
app.setFont(QFont("Segoe UI", 9))
screen = QRect(0, 0, 1920, 1080)


def shot(widget, name):
    widget.adjustSize()
    app.processEvents()
    grab = widget.grab()
    canvas = QPixmap(grab.size())
    canvas.fill(QColor("#3b4a5a"))
    painter = QPainter(canvas)
    painter.drawPixmap(0, 0, grab)
    painter.end()
    canvas.save(str(out / f"{name}.png"))
    print(name, grab.width(), grab.height())


bar = PromptBar()
bar.show_settings(settings.Settings())
bar.open(screen)
shot(bar, "prompt-watch")
bar.show_settings(settings.Settings(planner="claude", mode=protocol.MODE_DRIVE, drive_consent=True))
bar.field.setText("Sort my downloads by date")
shot(bar, "prompt-act")

hud = Hud()
hud.set_screen(screen)
hud.set_planner("Claude Code")
hud.show_busy("Working")
hud.show_step('click 640 360; type "notepad"; press return')
shot(hud, "hud-busy")
hud.show_confirm("c1", "press return (the focused element is unknown)", 60)
shot(hud, "hud-confirm")
hud.clear()
hud.show_result(
    "Done",
    "I opened your Downloads folder and sorted it by date. The newest file is holiday-photos.zip, from today.",
    "done",
)
shot(hud, "hud-done")
hud.clear()
hud.show_result("Problem", "Codex error: You have hit your usage limit. Try again at 7:58 PM.", "error")
shot(hud, "hud-problem")

for name in ("gemini", "nvidia"):
    window = key_dialog("Key", key_question(name, "saved" if name == "nvidia" else ""))
    window.setTextValue("made-up-key-0123456789")
    window.show()
    shot(window, f"key-{name}")
