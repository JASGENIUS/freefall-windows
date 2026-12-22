"""Colours, sizes and type for the Freefall windows."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont

INK = "#0D1117"  # the panel
INK_RAISED = "#161C26"  # chips and buttons on the panel
HAIRLINE = "rgba(255, 255, 255, 26)"
TEXT = "#EEF2F7"
TEXT_SOFT = "#93A0B3"
SKY = "#59C2FF"  # thinking, listening
AMBER = "#FFB454"  # waiting for the user
MINT = "#6FE3A1"  # done
CORAL = "#FF6B6B"  # errors and stop

PANEL_RADIUS = 18
SHADOW_MARGIN = 28
PROMPT_WIDTH = 440
HUD_WIDTH = 360
PILL_WIDTH = 250
PILL_HEIGHT = 32
PILL_RADIUS = 15  # Qt draws square corners when the radius is more than half the height
FROM_TOP = 14  # the gap between the top of the screen and a panel

UI_FAMILIES = ["Segoe UI Variable Text", "Segoe UI"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas"]

TONE_COLOURS = {"idle": TEXT_SOFT, "busy": SKY, "wait": AMBER, "done": MINT, "error": CORAL}


def ui_font(points: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QFont()
    font.setFamilies(UI_FAMILIES)
    font.setPointSizeF(points)
    font.setWeight(weight)
    return font


def mono_font(points: float) -> QFont:
    font = QFont()
    font.setFamilies(MONO_FAMILIES)
    font.setPointSizeF(points)
    return font


def colour(name: str) -> QColor:
    return QColor(TONE_COLOURS.get(name, name))


PANEL_STYLE = f"""
#panel {{
    background: {INK};
    border: 1px solid {HAIRLINE};
    border-radius: {PANEL_RADIUS}px;
}}
#panel[accent="true"] {{ border: 1px solid rgba(89, 194, 255, 150); }}
#panel[pill="true"] {{ border-radius: {PILL_RADIUS}px; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#soft {{ color: {TEXT_SOFT}; }}
QLineEdit {{
    color: {TEXT};
    background: transparent;
    border: none;
    selection-background-color: {SKY};
    selection-color: {INK};
}}
QPushButton {{
    color: {TEXT};
    background: {INK_RAISED};
    border: 1px solid {HAIRLINE};
    border-radius: 9px;
    padding: 5px 12px;
}}
QPushButton:hover {{ border-color: rgba(255, 255, 255, 70); }}
QPushButton:focus {{ border-color: {SKY}; }}
QPushButton#primary {{ background: {SKY}; color: {INK}; border-color: {SKY}; font-weight: 600; }}
QPushButton#chip {{ color: {TEXT_SOFT}; padding: 4px 10px; border-radius: 11px; }}
QPushButton#chip[active="true"] {{ color: {AMBER}; border-color: rgba(255, 180, 84, 110); }}
"""
