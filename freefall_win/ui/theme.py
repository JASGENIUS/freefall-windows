"""Colours, sizes and type for the Freefall windows.

Freefall lies over whatever is on the screen, so it brings no colour of its own: greys that follow Windows' light or
dark mode. The one thing with a colour is the small parachute. The user picks it for the pointer, and on the card it
says what is going on."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from ..words import IS_MAC


class Shade(NamedTuple):
    """One set of greys. `ink` is text, and the fill of the one button that matters."""

    window: str
    rail: str
    card: str
    hover: str
    picked: str
    line: str
    edge: str  # of a field, a switch or a panel: has to be seen against the window
    ink: str
    soft: str
    on_ink: str
    name: str


DAY = Shade(
    "#F6F6F6", "#EDEDED", "#FFFFFF", "#F1F1F1", "#DFDFDF", "#E7E7E7", "#8C8C8C", "#1B1B1B", "#5F5F5F", "#FFFFFF", "day"
)
NIGHT = Shade(
    "#1E1E1E",
    "#181818",
    "#282828",
    "#313131",
    "#404040",
    "#363636",
    "#7E7E7E",
    "#F3F3F3",
    "#A9A9A9",
    "#1B1B1B",
    "night",
)

# On a MacBook, what hangs from the notch is as black as the notch, in light mode too.
NOTCH = NIGHT._replace(card="#000000", line="#000000", hover="#262626", picked="#3A3A3A", on_ink="#000000")

WHITE, BLACK = "#FFFFFF", "#1B1B1B"
AMBER, RED = "#F2A900", "#E5484D"

SHADOW = 16  # how far a panel's shadow reaches
PANEL_RADIUS = 16
PILL_RADIUS = 11
CARD_RADIUS = 10
PROMPT_WIDTH = 460
HUD_WIDTH = 396
PILL_HEIGHT = 28
BUTTON_HEIGHT = 32  # Qt draws square corners when a radius is more than half the height
CHIP_HEIGHT = 28
FROM_TOP = 0  # panels hang from the edge itself
BESIDE_NOTCH = 67.5  # how far the bar and the card reach out on each side of a notch
EAR = 38  # how far the shape reaches out beside the notch, when there is only a small sign on it
EAR_CHIP_HEIGHT = 22
NOTCH_RADIUS, LOW_RADIUS, TALL_RADIUS = 9, 11, 18  # at the bottom: the notch, a small sign, a bar or a card
NOTCH_FLARE, LOW_FLARE, FLARE = 5, 6, 10  # where the shape leaves the edge of the screen
ART = Path(__file__).parent / "art"

TITLE_FAMILIES = ["Segoe UI Variable Display", "Segoe UI"]
TEXT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI"]

# What is going on, as the colour of the card's parachute. None: the colour of the text.
AT_WORK, YOUR_TURN, TO_READ, WRONG = "work", "turn", "read", "wrong"
SIGNALS = {AT_WORK: None, YOUR_TURN: AMBER, TO_READ: None, WRONG: RED}
TONES = {"idle": TO_READ, "done": TO_READ, "wait": YOUR_TURN, "error": WRONG}


def shade() -> Shade:
    """The greys that go with Windows' mode right now."""
    dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return NIGHT if dark else DAY


def _font(families: list[str], pixels: float, weight: QFont.Weight) -> QFont:
    if IS_MAC:  # the system's own font, which no program may ask for by name
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    else:
        font = QFont()
        font.setFamilies(families)
    font.setPixelSize(round(pixels))
    font.setWeight(weight)
    return font


def title_font(pixels: float, weight: QFont.Weight = QFont.Weight.DemiBold) -> QFont:
    return _font(TITLE_FAMILIES, pixels, weight)


def text_font(pixels: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    return _font(TEXT_FAMILIES, pixels, weight)


def _palette(greys: Shade) -> QPalette:
    role = QPalette.ColorRole
    colours = {
        greys.window: (role.Window,),
        greys.card: (role.Base, role.Button, role.AlternateBase),
        greys.ink: (role.WindowText, role.Text, role.ButtonText, role.Link, role.Accent, role.Highlight),
        greys.on_ink: (role.HighlightedText,),
        greys.soft: (role.PlaceholderText,),
    }
    palette = QPalette(QColor(greys.card), QColor(greys.window))
    for colour, roles in colours.items():
        for one in roles:
            palette.setColor(one, QColor(colour))
    for one in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, one, QColor(greys.soft))
    return palette


def _colour(app: QApplication) -> None:
    greys = shade()
    app.setPalette(_palette(greys))
    app.setStyleSheet(app_style(greys))


def dress(app: QApplication) -> None:
    """The same controls on every PC, in Windows' light or dark mode, and changing with it. Windows' own controls
    differ between its versions."""
    app.setStyle("Fusion")
    app.setFont(text_font(14))
    _colour(app)
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: _colour(app))


def panel_style(greys: Shade, *, in_notch: bool = False) -> str:
    """What is on a panel that lies over other windows. In a notch there is no room for chips: they are words."""
    words = f"""
QPushButton#quiet, QPushButton#mode {{ background: transparent; padding: 0; color: {greys.soft}; }}
QPushButton#quiet:hover, QPushButton#mode:hover, QPushButton#mode[active="true"] {{ color: {greys.ink}; }}
QPushButton#mode[active="true"] {{ background: transparent; }}
"""
    return f"""
QLabel {{ color: {greys.ink}; background: transparent; }}
QLabel#soft {{ color: {greys.soft}; }}
QLineEdit {{
    color: {greys.ink};
    background: transparent;
    border: none;
    placeholder-text-color: {greys.soft};
    selection-background-color: {greys.ink};
    selection-color: {greys.on_ink};
}}
QPushButton {{
    color: {greys.ink};
    background: {greys.hover};
    border: 2px solid transparent;
    border-radius: {BUTTON_HEIGHT // 2}px;
    padding: 0 16px;
}}
QPushButton:hover {{ background: {greys.picked}; }}
QPushButton:focus {{ border-color: {greys.edge}; }}
QPushButton#solid {{ background: {greys.ink}; color: {greys.on_ink}; padding: 0 20px; }}
QPushButton#quiet, QPushButton#mode {{ border-radius: {CHIP_HEIGHT // 2}px; padding: 0 12px; }}
QPushButton#quiet {{ color: {greys.soft}; background: transparent; padding: 0 6px; }}
QPushButton#quiet:hover {{ color: {greys.ink}; }}
QPushButton#mode[active="true"] {{ background: {greys.ink}; color: {greys.on_ink}; }}
{words if in_notch else ""}
"""


PICTURES = tuple(f"{name}-{ink}" for name in ("down", "right", "check") for ink in ("day", "night"))


def missing_pictures() -> list[str]:
    """Pictures of the controls that did not come with this copy. Qt says nothing and draws no arrow."""
    return [name for name in PICTURES if not (ART / f"{name}.svg").is_file()]


def app_style(greys: Shade) -> str:
    """The controls in the settings, in questions and in the tray menu. Panels have their own."""

    def art(name: str) -> str:
        return f'url("{(ART / name).as_posix()}-{greys.name}.svg")'

    return f"""
#sheet, #page, QDialog {{ background: {greys.window}; }}
#sheet QLabel, QDialog QLabel {{ background: transparent; }}
#card {{ background: {greys.card}; border: 1px solid {greys.line}; border-radius: {CARD_RADIUS}px; }}
#divider {{ background: {greys.line}; }}
#sheet QLineEdit, #sheet QComboBox, QDialog QLineEdit {{
    background: {greys.window};
    color: {greys.ink};
    border: 1px solid {greys.line};
    border-radius: 7px;
    padding: 0 10px;
    min-height: 32px;
    selection-background-color: {greys.ink};
    selection-color: {greys.on_ink};
    placeholder-text-color: {greys.soft};
}}
#sheet QLineEdit:hover, #sheet QComboBox:hover {{ border-color: {greys.edge}; }}
#sheet QLineEdit:focus, #sheet QComboBox:focus, QDialog QLineEdit:focus {{ border-color: {greys.ink}; }}
#sheet #search {{ background: {greys.card}; }}
#sheet QComboBox::drop-down {{ border: none; width: 28px; }}
#sheet QComboBox::down-arrow {{ image: {art("down")}; width: 12px; height: 12px; }}
#sheet QComboBox QAbstractItemView {{
    background: {greys.card};
    color: {greys.ink};
    border: 1px solid {greys.edge};
    outline: none;
    selection-background-color: {greys.picked};
    selection-color: {greys.ink};
}}
#sheet QPushButton, QDialog QPushButton {{
    background: {greys.card};
    color: {greys.ink};
    border: 1px solid {greys.line};
    border-radius: 7px;
    padding: 0 14px;
    min-height: 32px;
    max-height: 32px;
}}
#sheet QPushButton:hover, QDialog QPushButton:hover {{ background: {greys.hover}; border-color: {greys.edge}; }}
#sheet QPushButton:focus, QDialog QPushButton:focus {{ border-color: {greys.ink}; }}
#sheet QPushButton#primary, QDialog QPushButton:default {{
    background: {greys.ink};
    color: {greys.on_ink};
    border-color: {greys.ink};
    font-weight: 600;
}}
#sheet QPushButton#primary:focus, QDialog QPushButton:default:focus {{ border: 2px solid {greys.edge}; }}
#sheet QPushButton#primary:disabled {{
    background: transparent;
    color: {greys.soft};
    border-color: {greys.line};
}}
#rail {{ background: {greys.rail}; color: {greys.ink}; border: none; outline: none; padding: 14px 10px; }}
#rail::item {{ padding: 0 10px; border-radius: 7px; margin: 1px 0; }}
#rail::item:hover {{ background: {greys.hover}; }}
#rail::item:selected {{ background: {greys.picked}; color: {greys.ink}; }}
#rail::item:disabled {{ background: transparent; color: {greys.soft}; }}
#sheet QTreeWidget {{
    background: {greys.card};
    color: {greys.ink};
    border: 1px solid {greys.line};
    border-radius: {CARD_RADIUS}px;
    padding: 5px;
    outline: none;
}}
#sheet QTreeWidget::item {{ border: none; padding: 0 8px; }}
#sheet QTreeWidget::item:hover {{ background: {greys.hover}; }}
#sheet QTreeWidget::item:disabled {{ background: transparent; color: {greys.soft}; }}
#sheet QTreeWidget::item:selected {{ background: {greys.picked}; color: {greys.ink}; }}
#sheet QScrollArea {{ background: {greys.window}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {greys.picked}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {greys.edge}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QToolTip {{ background: {greys.card}; color: {greys.ink}; border: 1px solid {greys.edge}; padding: 5px 8px; }}
QMenu {{ background: {greys.card}; color: {greys.ink}; border: 1px solid {greys.edge}; padding: 5px; }}
QMenu::item {{ padding: 6px 30px 7px 32px; border-radius: 5px; }}
QMenu::item:selected {{ background: {greys.picked}; }}
QMenu::item:disabled {{ background: transparent; color: {greys.soft}; }}
QMenu::separator {{ height: 1px; background: {greys.line}; margin: 5px 0; }}
QMenu::indicator {{ width: 14px; height: 14px; left: 9px; }}
QMenu::indicator:checked {{ image: {art("check")}; }}
QMenu::right-arrow {{ image: {art("right")}; width: 12px; height: 12px; right: 10px; }}
"""
