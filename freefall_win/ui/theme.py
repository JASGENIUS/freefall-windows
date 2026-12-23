"""Colours, sizes and type for the Freefall windows.

The look is a parachute's canopy: flat, strong cloth colours, and panels that hang from the top edge of the
screen. The colour says what is going on. Blue: Freefall is at work. Yellow: it is your turn. White: something to
read or to type in. Red: something went wrong."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

BLUE = "#1B3FCB"
SUN = "#FFCF1A"
WHITE = "#FFFFFF"
FLAG = "#C9261B"
BLACK = "#10131A"
SLATE = "#5B6475"  # quiet text on white
MIST = "#D5DDFF"  # quiet text on blue
RULE = "#8A93A5"  # edges of fields and buttons on white
HAIR = "#D6DAE3"  # lines that only divide
BLUE_LIT = "#2C50DB"  # blue under the pointer
WASH = "#EEF1FC"  # white under the pointer
ART = Path(__file__).parent / "art"

SHADOW = 16  # how far a panel's shadow reaches
PANEL_RADIUS = 14
PILL_RADIUS = 9
PROMPT_WIDTH = 440
HUD_WIDTH = 360
PILL_HEIGHT = 28
BUTTON_HEIGHT = 32  # Qt draws square corners when a radius is more than half the height
CHIP_HEIGHT = 28
FROM_TOP = 0  # panels hang from the edge itself

TITLE_FAMILIES = ["Segoe UI Variable Display", "Segoe UI"]
TEXT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI"]


class Cloth(NamedTuple):
    """The colours of one panel."""

    fill: str
    ink: str
    soft: str


AT_WORK = Cloth(BLUE, WHITE, MIST)
YOUR_TURN = Cloth(SUN, BLACK, "#4A3F0A")
TO_READ = Cloth(WHITE, BLACK, SLATE)
WRONG = Cloth(FLAG, WHITE, "#FFE1DE")

TONES = {"idle": TO_READ, "done": TO_READ, "wait": YOUR_TURN, "error": WRONG}


def _font(families: list[str], pixels: float, weight: QFont.Weight) -> QFont:
    font = QFont()
    font.setFamilies(families)
    font.setPixelSize(round(pixels))
    font.setWeight(weight)
    return font


def title_font(pixels: float, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    return _font(TITLE_FAMILIES, pixels, weight)


def text_font(pixels: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    return _font(TEXT_FAMILIES, pixels, weight)


def dress(app: QApplication) -> None:
    """White windows with blue controls on every PC. Windows' own controls differ between its versions, and in dark
    mode parts of them turn white on white in here."""
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    palette = QPalette(QColor(WHITE), QColor(WHITE))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(role, QColor(BLACK))
    for role in (QPalette.ColorRole.Accent, QPalette.ColorRole.Highlight, QPalette.ColorRole.Link):
        palette.setColor(role, QColor(BLUE))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(WHITE))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(SLATE))
    app.setPalette(palette)
    app.setFont(text_font(13))
    app.setStyleSheet(app_style())


def panel_style(cloth: Cloth) -> str:
    """Everything on a panel takes its colours from the panel's cloth."""
    return f"""
QLabel {{ color: {cloth.ink}; background: transparent; }}
QLabel#soft {{ color: {cloth.soft}; }}
QLineEdit {{
    color: {cloth.ink};
    background: transparent;
    border: none;
    placeholder-text-color: {cloth.soft};
    selection-background-color: {BLUE};
    selection-color: {WHITE};
}}
QPushButton {{
    color: {cloth.ink};
    background: transparent;
    border: 2px solid transparent;
    border-radius: {BUTTON_HEIGHT // 2}px;
    padding: 0 14px;
}}
QPushButton:hover {{ text-decoration: underline; }}
QPushButton:focus {{ border-color: {cloth.ink}; }}
QPushButton#solid {{ background: {BLACK}; color: {WHITE}; border-color: {BLACK}; padding: 0 20px; }}
QPushButton#solid:focus {{ border-color: {BLUE}; }}
QPushButton#quiet, QPushButton#mode {{ border-radius: {CHIP_HEIGHT // 2}px; }}
QPushButton#quiet {{ color: {cloth.soft}; padding: 0 6px; }}
QPushButton#quiet:focus {{ border-color: {BLUE}; }}
QPushButton#mode {{ color: {BLUE}; border-color: {BLUE}; }}
QPushButton#mode[active="true"] {{ background: {BLUE}; color: {WHITE}; }}
QPushButton#mode:focus {{ border-color: {BLACK}; }}
"""


PICTURES = ("down", "right", "right-white", "check", "check-white", "on", "off")


def missing_pictures() -> list[str]:
    """Pictures of the controls that did not come with this copy. Qt says nothing and draws no switch."""
    return [name for name in PICTURES if not (ART / f"{name}.svg").is_file()]


def _art(name: str) -> str:
    return f'url("{(ART / name).as_posix()}.svg")'


def app_style() -> str:
    """The controls in the settings, in questions and in the tray menu. Panels have their own."""
    return f"""
#sheet, #page, QDialog {{ background: {WHITE}; }}
#sheet QLineEdit, #sheet QComboBox, QDialog QLineEdit {{
    background: {WHITE};
    color: {BLACK};
    border: 1px solid {RULE};
    border-radius: 6px;
    padding: 0 9px;
    min-height: 30px;
    selection-background-color: {BLUE};
    selection-color: {WHITE};
    placeholder-text-color: {SLATE};
}}
#sheet QLineEdit:focus, #sheet QComboBox:focus, QDialog QLineEdit:focus {{ border: 2px solid {BLUE}; padding: 0 8px; }}
#sheet QComboBox::drop-down {{ border: none; width: 28px; }}
#sheet QComboBox::down-arrow {{ image: {_art("down")}; width: 12px; height: 12px; }}
#sheet QComboBox QAbstractItemView {{
    background: {WHITE};
    color: {BLACK};
    border: 1px solid {RULE};
    outline: none;
    selection-background-color: {BLUE};
    selection-color: {WHITE};
}}
#sheet QCheckBox {{ spacing: 10px; padding: 3px 6px 3px 0; border: 2px solid transparent; border-radius: 8px; }}
#sheet QCheckBox:focus {{ border-color: #B9C6F6; }}
#sheet QCheckBox::indicator {{ width: 36px; height: 20px; image: {_art("off")}; }}
#sheet QCheckBox::indicator:checked {{ image: {_art("on")}; }}
#sheet QPushButton, QDialog QPushButton {{
    background: {WHITE};
    color: {BLACK};
    border: 1px solid {RULE};
    border-radius: 15px;
    padding: 0 16px;
    min-height: 30px;
    max-height: 30px;
}}
#sheet QPushButton:hover, QDialog QPushButton:hover {{ background: {WASH}; border-color: {BLUE}; }}
#sheet QPushButton:focus, QDialog QPushButton:focus {{ border: 2px solid {BLUE}; padding: 0 15px; min-height: 28px; max-height: 28px; }}
#sheet QPushButton#primary, QDialog QPushButton:default {{ background: {BLUE}; color: {WHITE}; border-color: {BLUE}; font-weight: 600; }}
#sheet QPushButton#primary:hover, QDialog QPushButton:default:hover {{ background: {BLUE_LIT}; }}
#sheet QPushButton#primary:focus, QDialog QPushButton:default:focus {{ border-color: {BLACK}; }}
#sheet QPushButton#primary:disabled {{ background: #E9ECF3; color: {SLATE}; border-color: #E9ECF3; }}
#rail {{ background: {BLUE}; color: {WHITE}; border: none; outline: none; padding: 14px 0 14px 12px; }}
#rail::item {{ padding: 0 12px; border: none; border-top-left-radius: 9px; border-bottom-left-radius: 9px; }}
#rail::item:hover {{ background: {BLUE_LIT}; }}
#rail::item:disabled {{ background: transparent; color: {MIST}; }}
#rail::item:selected {{ background: {WHITE}; color: {BLUE}; }}
#sheet QTreeWidget {{ background: {WHITE}; color: {BLACK}; border: 1px solid {HAIR}; border-radius: 6px; outline: none; }}
#sheet QTreeWidget::item {{ border: none; padding: 0 6px; }}
#sheet QTreeWidget::item:hover {{ background: {WASH}; }}
#sheet QTreeWidget::item:disabled {{ background: transparent; color: {SLATE}; }}
#sheet QTreeWidget::item:selected {{ background: {BLUE}; color: {WHITE}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #B4BBC9; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {SLATE}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QToolTip {{ background: {BLACK}; color: {WHITE}; border: none; padding: 5px 8px; }}
QMenu {{ background: {WHITE}; color: {BLACK}; border: 1px solid {HAIR}; padding: 6px 0; }}
QMenu::item {{ padding: 6px 30px 7px 34px; }}
QMenu::item:selected {{ background: {BLUE}; color: {WHITE}; }}
QMenu::item:disabled {{ background: transparent; color: {SLATE}; }}
QMenu::separator {{ height: 1px; background: {HAIR}; margin: 6px 0; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 11px; }}
QMenu::indicator:checked {{ image: {_art("check")}; }}
QMenu::indicator:checked:selected {{ image: {_art("check-white")}; }}
QMenu::right-arrow {{ image: {_art("right")}; width: 12px; height: 12px; right: 10px; }}
QMenu::right-arrow:selected {{ image: {_art("right-white")}; }}
"""
