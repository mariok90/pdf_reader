"""Suchleiste über der Seitenansicht (Strg+F)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QToolButton


class _SearchEdit(QLineEdit):
    nextRequested = Signal()
    prevRequested = Signal()
    closeRequested = Signal()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.prevRequested.emit()
            else:
                self.nextRequested.emit()
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            self.closeRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class SearchBar(QFrame):
    """Eingabefeld, Vor/Zurück, Trefferzahl, Schließen.

    `searchChanged` kommt kurz nach dem Tippen (gebündelt), damit nicht bei jedem Buchstaben
    das ganze Dokument durchsucht wird."""
    searchChanged = Signal(str)
    nextRequested = Signal()
    prevRequested = Signal()
    closed = Signal()

    DELAY_MS = 250

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("searchbar")
        self.setStyleSheet("#searchbar { border-bottom: 1px solid palette(mid); }")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(6)
        lay.addWidget(QLabel("Suchen:"))
        self.edit = _SearchEdit(self)
        self.edit.setPlaceholderText("Text im Dokument suchen")
        self.edit.setClearButtonEnabled(True)
        self.edit.setMinimumWidth(260)
        lay.addWidget(self.edit)
        self.prev_btn = QToolButton(self)
        self.prev_btn.setText("▲")
        self.prev_btn.setToolTip("Vorheriger Treffer (Umschalt+Enter, Umschalt+F3)")
        self.next_btn = QToolButton(self)
        self.next_btn.setText("▼")
        self.next_btn.setToolTip("Nächster Treffer (Enter, F3)")
        lay.addWidget(self.prev_btn)
        lay.addWidget(self.next_btn)
        self.count_label = QLabel(self)
        self.count_label.setMinimumWidth(150)
        lay.addWidget(self.count_label)
        lay.addStretch(1)
        close_btn = QToolButton(self)
        close_btn.setText("✕")
        close_btn.setToolTip("Suche schließen (Esc)")
        close_btn.setAutoRaise(True)
        lay.addWidget(close_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(self.DELAY_MS)
        self._timer.timeout.connect(self.flush)
        self.edit.textChanged.connect(lambda _t: self._timer.start())
        self.edit.nextRequested.connect(self._next)
        self.edit.prevRequested.connect(self._prev)
        self.edit.closeRequested.connect(self.closed)
        self.next_btn.clicked.connect(self._next)
        self.prev_btn.clicked.connect(self._prev)
        close_btn.clicked.connect(self.closed)
        self.set_result(None)

    def text(self) -> str:
        return self.edit.text()

    def flush(self) -> bool:
        """Noch ausstehende Suche sofort auslösen. True, wenn eine neue Suche lief."""
        if self._timer.isActive():
            self._timer.stop()
            self.searchChanged.emit(self.edit.text())
            return True
        return False

    def _next(self):
        if not self.flush():
            self.nextRequested.emit()

    def _prev(self):
        if not self.flush():
            self.prevRequested.emit()

    def focus_input(self) -> None:
        self.edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.edit.selectAll()

    def set_result(self, current: int | None, total: int = 0) -> None:
        """current: 0-basiert, None = keine Suche aktiv."""
        has = total > 0
        self.prev_btn.setEnabled(has)
        self.next_btn.setEnabled(has)
        if current is None or not self.edit.text().strip():
            self.count_label.setText("")
            self.count_label.setStyleSheet("")
        elif not has:
            self.count_label.setText("Keine Treffer")
            self.count_label.setStyleSheet("color: #c5221f;")
        else:
            word = "Treffer"
            self.count_label.setText(f"{current + 1} von {total} {word}")
            self.count_label.setStyleSheet("")
