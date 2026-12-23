"""Write the app icon as an .ico file, for the Start menu shortcut. Each size is drawn, not shrunk."""

import io
import sys

from PIL import Image
from PySide6.QtCore import QBuffer
from PySide6.QtWidgets import QApplication

from freefall_win.ui.widgets import ICON_SIZES, canopy_picture

app = QApplication([])


def picture(size: int) -> Image.Image:
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    if not canopy_picture(size).save(buffer, "PNG"):
        raise RuntimeError(f"the icon could not be drawn at {size} pixels")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")


*smaller, largest = [picture(size) for size in ICON_SIZES]
largest.save(sys.argv[1], "ICO", sizes=[(size, size) for size in ICON_SIZES], append_images=smaller)
print("icon written:", sorted(Image.open(sys.argv[1]).info["sizes"]))
