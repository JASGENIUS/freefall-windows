"""Write the app icon as an .ico file, for the Start menu shortcut."""

import sys

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QApplication

from freefall_win.ui.widgets import app_icon

app = QApplication([])
ok = app_icon().pixmap(QSize(64, 64)).save(sys.argv[1], "ICO")
print("icon written:", ok)
raise SystemExit(0 if ok else 1)
