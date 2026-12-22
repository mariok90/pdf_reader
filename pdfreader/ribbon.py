"""Reiterleiste (Ribbon): Reiter oben, darunter gruppierte Werkzeuge mit Symbol und Beschriftung."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QStackedWidget, QTabBar,
                               QToolButton, QVBoxLayout, QWidget)

BIG = QSize(26, 26)
SMALL = QSize(18, 18)


class RibbonGroup(QWidget):
    """Werkzeuggruppe mit Titel darunter. Große Knöpfe: Symbol über Text.
    Kleine Knöpfe: bis zu drei untereinander, Symbol neben Text."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 0, 2, 0)
        v.setSpacing(0)
        self.row = QHBoxLayout()
        self.row.setSpacing(2)
        v.addLayout(self.row, 1)
        cap = QLabel(title)
        cap.setObjectName("ribbonCaption")
        cap.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        v.addWidget(cap)
        self._column: QVBoxLayout | None = None
        self.buttons: dict[QAction, QToolButton] = {}

    def _button(self, action: QAction, menu: QMenu | None, split: bool) -> QToolButton:
        b = QToolButton(self)
        b.setDefaultAction(action)
        b.setAutoRaise(True)
        if menu is not None:
            b.setMenu(menu)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup if split
                           else QToolButton.ToolButtonPopupMode.InstantPopup)
        self.buttons[action] = b
        return b

    def big(self, action: QAction, menu: QMenu | None = None, split: bool = True) -> QToolButton:
        self._column = None
        b = self._button(action, menu, split)
        b.setProperty("big", True)
        b.setIconSize(BIG)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.row.addWidget(b)
        return b

    def small(self, action: QAction, menu: QMenu | None = None, split: bool = True) -> QToolButton:
        if self._column is None or self._column.count() >= 3:
            self._column = QVBoxLayout()
            self._column.setSpacing(0)
            self.row.addLayout(self._column)
        b = self._button(action, menu, split)
        b.setIconSize(SMALL)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setProperty("small", True)
        self._column.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        return b

    def finish(self) -> None:
        if self._column is not None:
            self._column.addStretch(1)


class Ribbon(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ribbon")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.top = QWidget(self)
        self.top.setObjectName("ribbonTop")
        self.top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        th = QHBoxLayout(self.top)
        th.setContentsMargins(8, 6, 8, 0)
        th.setSpacing(4)
        self.logo = QLabel(self.top)
        self.logo.setObjectName("appLogo")
        th.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tabs = QTabBar(self.top)
        self.tabs.setObjectName("ribbonTabs")
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        th.addWidget(self.tabs, 0, Qt.AlignmentFlag.AlignBottom)
        th.addStretch(1)
        # Rechts oben: Schnellzugriff (Speichern, Rückgängig, Design …); Platz z. B. für ein Suchfeld
        self.corner = QHBoxLayout()
        self.corner.setSpacing(2)
        th.addLayout(self.corner)
        v.addWidget(self.top)

        self.pages = QStackedWidget(self)
        self.pages.setObjectName("ribbonPages")
        v.addWidget(self.pages)
        self.tabs.currentChanged.connect(self.pages.setCurrentIndex)
        self.groups: list[RibbonGroup] = []

    def add_tab(self, title: str) -> QHBoxLayout:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(8, 4, 8, 2)
        h.setSpacing(2)
        h.addStretch(1)
        self.pages.addWidget(page)
        self.tabs.addTab(title)
        return h

    def add_group(self, tab: QHBoxLayout, title: str) -> RibbonGroup:
        g = RibbonGroup(title)
        idx = tab.count() - 1  # vor dem Stretch einfügen
        if idx > 0:
            sep = QFrame()
            sep.setObjectName("ribbonSep")
            sep.setFrameShape(QFrame.Shape.VLine)
            tab.insertWidget(idx, sep)
            idx += 1
        tab.insertWidget(idx, g)
        self.groups.append(g)
        return g

    def corner_button(self, action: QAction, menu: QMenu | None = None) -> QToolButton:
        b = QToolButton(self.top)
        b.setDefaultAction(action)
        b.setAutoRaise(True)
        b.setIconSize(SMALL)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        if menu is not None:
            b.setMenu(menu)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.corner.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
        return b

    def all_buttons(self) -> list[QToolButton]:
        return self.findChildren(QToolButton)
