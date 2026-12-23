"""Farbschema der App: hell, dunkel oder automatisch nach der Systemeinstellung.

Die App setzt Stil (Fusion), Farbpalette und Stylesheet selbst. Dadurch sieht sie unter
Windows und macOS gleich aus, und alle Texte bleiben in beiden Modi lesbar.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

MODES = {"system": "Wie System", "light": "Hell", "dark": "Dunkel"}


@dataclass(frozen=True)
class Theme:
    name: str           # "light" oder "dark"
    window: str         # Fensterhintergrund
    panel: str          # Leisten, Seitenleiste
    raised: str         # Eingabefelder, Knöpfe
    line: str           # Trennlinien
    text: str
    muted: str          # Nebentexte, Gruppentitel
    icon: str           # Symbolfarbe
    disabled: str
    accent: str
    accent_text: str    # Text/Symbol auf Akzentfläche (aktiver Reiter, gewähltes Werkzeug)
    accent_soft: str    # Hintergrund gewähltes Werkzeug / gewählte Seite
    hover: str
    canvas: str         # Hintergrund hinter den Seiten
    page_border: str
    danger: str

    @property
    def dark(self) -> bool:
        return self.name == "dark"


LIGHT = Theme(
    name="light", window="#f3f4f6", panel="#ffffff", raised="#ffffff", line="#e5e7eb",
    text="#1f2937", muted="#6b7280", icon="#374151", disabled="#c0c4cc",
    accent="#4f46e5", accent_text="#4338ca", accent_soft="#eef2ff", hover="#f3f4f6",
    canvas="#e6e8ec", page_border="#cfd3da", danger="#c5221f",
)

DARK = Theme(
    name="dark", window="#121318", panel="#1b1d23", raised="#23262f", line="#2c2f39",
    text="#e7e9ee", muted="#8b90a0", icon="#b4b9c7", disabled="#4b4f5c",
    accent="#8b7bff", accent_text="#d4ccff", accent_soft="#2c2745", hover="#262934",
    canvas="#0e0f13", page_border="#0e0f13", danger="#ff7b72",
)


def system_is_dark() -> bool:
    hints = QGuiApplication.styleHints()
    scheme = getattr(hints, "colorScheme", None)
    if scheme is not None:  # Qt ≥ 6.5
        cs = scheme()
        if cs == Qt.ColorScheme.Dark:
            return True
        if cs == Qt.ColorScheme.Light:
            return False
    # Rückfall: Helligkeit der vom System gelieferten Palette
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def resolve(mode: str) -> Theme:
    if mode == "light":
        return LIGHT
    if mode == "dark":
        return DARK
    return DARK if system_is_dark() else LIGHT


def palette(t: Theme) -> QPalette:
    p = QPalette()
    c = QColor
    R = QPalette.ColorRole
    for role, col in ((R.Window, t.window), (R.WindowText, t.text), (R.Base, t.raised),
                      (R.AlternateBase, t.panel), (R.Text, t.text), (R.Button, t.raised),
                      (R.ButtonText, t.text), (R.ToolTipBase, t.raised), (R.ToolTipText, t.text),
                      (R.PlaceholderText, t.muted), (R.Highlight, t.accent),
                      (R.HighlightedText, "#ffffff"), (R.Link, t.accent), (R.BrightText, t.danger),
                      (R.Light, t.raised), (R.Midlight, t.line), (R.Mid, t.line),
                      (R.Dark, t.line), (R.Shadow, "#000000")):
        p.setColor(role, c(col))
    for role in (R.WindowText, R.Text, R.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, c(t.disabled))
    return p


def stylesheet(t: Theme) -> str:
    return f"""
    QToolTip {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.line}; padding: 4px 6px; }}
    QMenu {{ background: {t.panel}; border: 1px solid {t.line}; padding: 4px; }}
    QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 6px; color: {t.text}; }}
    QMenu::item:selected {{ background: {t.hover}; }}
    QMenu::item:disabled {{ color: {t.disabled}; }}
    QMenu::separator {{ height: 1px; background: {t.line}; margin: 4px 8px; }}

    /* --- Reiterleiste ------------------------------------------------- */
    QWidget#ribbon {{ background: {t.panel}; border-bottom: 1px solid {t.line}; }}
    QWidget#ribbonTop {{ background: {t.window}; border-bottom: 1px solid {t.line}; }}
    QTabBar#ribbonTabs::tab {{ background: transparent; color: {t.muted}; padding: 8px 16px 9px 16px;
        border-top-left-radius: 8px; border-top-right-radius: 8px; margin-right: 2px; font-weight: 500; }}
    QTabBar#ribbonTabs::tab:hover {{ color: {t.text}; background: {t.hover}; }}
    QTabBar#ribbonTabs::tab:selected {{ background: {t.panel}; color: {t.accent_text}; font-weight: 600;
        border: 1px solid {t.line}; border-bottom: 2px solid {t.panel}; margin-bottom: -1px; }}
    QStackedWidget#ribbonPages {{ background: {t.panel}; }}
    QWidget#ribbon QToolButton {{ border: none; border-radius: 8px; padding: 4px 6px; color: {t.text};
        background: transparent; }}
    QWidget#ribbon QToolButton[big="true"] {{ min-width: 58px; }}
    QWidget#ribbon QToolButton[small="true"] {{ padding: 2px 6px; }}
    QWidget#ribbon QToolButton:hover {{ background: {t.hover}; }}
    QWidget#ribbon QToolButton:pressed {{ background: {t.accent_soft}; }}
    QWidget#ribbon QToolButton:checked {{ background: {t.accent_soft}; color: {t.accent_text}; font-weight: 600; }}
    QWidget#ribbon QToolButton:disabled {{ color: {t.disabled}; }}
    QWidget#ribbon QToolButton::menu-button {{ border: none; width: 14px; }}
    QWidget#ribbon QToolButton::menu-indicator {{ image: none; width: 0; }}
    QLabel#ribbonCaption {{ color: {t.muted}; font-size: 11px; }}
    QFrame#ribbonSep {{ background: {t.line}; max-width: 1px; margin: 6px 4px; }}
    QLabel#appLogo {{ padding: 0 6px 0 4px; }}

    /* --- Ausfüllleiste ------------------------------------------------- */
    QFrame#fillbar {{ background: {t.accent_soft}; border-bottom: 1px solid {t.line}; }}
    QFrame#fillbar QLabel {{ color: {t.text}; background: transparent; }}
    QFrame#fillbar QToolButton {{ border: 1px solid transparent; border-radius: 7px; padding: 3px 8px;
        color: {t.text}; background: transparent; }}
    QFrame#fillbar QToolButton:hover {{ background: {t.hover}; }}
    QFrame#fillbar QToolButton:checked {{ background: {t.panel}; border: 1px solid {t.accent};
        color: {t.accent_text}; font-weight: 600; }}

    /* --- Suchleiste ---------------------------------------------------- */
    QFrame#searchbar {{ background: {t.panel}; }}
    QFrame#searchbar QToolButton {{ border: none; border-radius: 6px; padding: 3px 6px; background: transparent; }}
    QFrame#searchbar QToolButton:hover {{ background: {t.hover}; }}
    QFrame#searchbar QLineEdit {{ border: 1px solid {t.line}; border-radius: 7px; padding: 3px 6px;
        background: {t.raised}; color: {t.text}; }}
    QFrame#searchbar QLineEdit:focus {{ border: 1px solid {t.accent}; }}

    /* --- Seitenleiste und Statusleiste --------------------------------- */
    QListWidget#thumbs {{ background: {t.panel}; border: none; border-right: 1px solid {t.line};
        padding: 8px; outline: 0; }}
    QListWidget#thumbs::item {{ border-radius: 8px; padding: 8px 4px 4px 4px; color: {t.muted};
        border: 2px solid transparent; }}
    QListWidget#thumbs::item:hover {{ background: {t.hover}; }}
    QListWidget#thumbs::item:selected {{ background: {t.accent_soft}; color: {t.accent_text};
        border: 2px solid {t.accent}; font-weight: 600; }}
    QWidget#commentPanel {{ background: {t.panel}; }}
    QWidget#commentPanel QLabel {{ color: {t.text}; background: transparent; }}
    QListWidget#comments {{ background: {t.panel}; border: none; outline: 0; color: {t.text}; }}
    QListWidget#comments::item {{ border-radius: 8px; padding: 6px; margin-bottom: 2px;
        border: 1px solid {t.line}; background: {t.raised}; color: {t.text}; }}
    QListWidget#comments::item:hover {{ background: {t.hover}; }}
    QListWidget#comments::item:selected {{ background: {t.accent_soft}; color: {t.accent_text};
        border: 1px solid {t.accent}; }}
    QSplitter::handle {{ background: {t.line}; }}
    QStatusBar {{ background: {t.panel}; border-top: 1px solid {t.line}; color: {t.muted}; }}
    QStatusBar QLabel {{ color: {t.muted}; padding: 0 4px; }}
    QStatusBar::item {{ border: none; }}

    /* --- Bildlaufleisten ------------------------------------------------ */
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
    QScrollBar::handle {{ background: {t.disabled}; border-radius: 4px; min-height: 32px; min-width: 32px; }}
    QScrollBar::handle:hover {{ background: {t.muted}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    """


def apply(app: QApplication, t: Theme) -> None:
    if app.style().name().lower() != "fusion":
        app.setStyle(QStyleFactory.create("Fusion"))
    app.setPalette(palette(t))
    app.setStyleSheet(stylesheet(t))
