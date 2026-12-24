"""Write the app icon: an .ico file for the Start menu shortcut, or an .icns file for a Mac. Each size is drawn, not
shrunk.

Usage: make_icon.py freefall_win/freefall.ico
       make_icon.py freefall_win/mac_app/Freefall.icns
"""

import io
import sys

from PIL import Image
from PySide6.QtCore import QBuffer
from PySide6.QtWidgets import QApplication

from freefall_win.ui.widgets import ICON_SIZES, canopy_picture

MAC_SIZES = (32, 64, 128, 256, 512, 1024)
MAC_TILE = 824 / 1024
app = QApplication([])


def picture(size: int) -> Image.Image:
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    if not canopy_picture(size).save(buffer, "PNG"):
        raise RuntimeError(f"the icon could not be drawn at {size} pixels")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")


def for_mac(size: int) -> Image.Image:
    """A Mac's icons have room around them."""
    tile, whole = picture(round(size * MAC_TILE)), Image.new("RGBA", (size, size))
    whole.paste(tile, ((size - tile.width) // 2, (size - tile.height) // 2))
    return whole


if sys.argv[1].endswith(".icns"):
    *smaller, largest = [for_mac(size) for size in MAC_SIZES]
    largest.save(sys.argv[1], "ICNS", append_images=smaller)
else:
    *smaller, largest = [picture(size) for size in ICON_SIZES]
    largest.save(sys.argv[1], "ICO", sizes=[(size, size) for size in ICON_SIZES], append_images=smaller)
print("icon written:", sorted(Image.open(sys.argv[1]).info["sizes"]))
