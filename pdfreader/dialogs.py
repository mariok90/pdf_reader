"""Dialoge: Zusammenführen, Seiten wählen."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from . import core

OPEN_FILTER = (
    "Alle unterstützten Dateien ("
    + " ".join(f"*{e}" for e in sorted(core.SUPPORTED_EXTENSIONS))
    + ");;PDF (*.pdf);;Bilder ("
    + " ".join(f"*{e}" for e in sorted(core.IMAGE_EXTENSIONS))
    + ");;Alle Dateien (*.*)"
)


class _DropList(QListWidget):
    """Liste, die Dateien per Drag & Drop annimmt und intern umsortierbar ist."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setAcceptDrops(True)

    def add_paths(self, paths):
        for p in paths:
            p = str(p)
            if Path(p).suffix.lower() not in core.SUPPORTED_EXTENSIONS:
                continue
            item = QListWidgetItem(Path(p).name)
            item.setToolTip(p)
            item.setData(Qt.ItemDataRole.UserRole, p)
            self.addItem(item)

    def paths(self) -> list[str]:
        return [self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())]

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            self.add_paths(u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile())
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class MergeDialog(QDialog):
    """Dateien auswählen und sortieren, die zu einer neuen PDF zusammengeführt werden."""

    def __init__(self, parent=None, initial_paths=None, title="Neue PDF zusammenstellen",
                 ok_text="Zusammenführen"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 420)
        self.last_dir = ""

        self.list = _DropList(self)
        if initial_paths:
            self.list.add_paths(initial_paths)

        hint = QLabel("PDFs, Bilder (PNG, JPG …) und weitere Dateien hinzufügen oder hierher ziehen. "
                      "Reihenfolge per Drag & Drop oder mit den Pfeil-Knöpfen ändern.")
        hint.setWordWrap(True)

        add_btn = QPushButton("Dateien hinzufügen …")
        rm_btn = QPushButton("Entfernen")
        up_btn = QPushButton("▲ Nach oben")
        down_btn = QPushButton("▼ Nach unten")
        add_btn.clicked.connect(self._add)
        rm_btn.clicked.connect(self._remove)
        up_btn.clicked.connect(lambda: self._move(-1))
        down_btn.clicked.connect(lambda: self._move(1))

        side = QVBoxLayout()
        for b in (add_btn, rm_btn, up_btn, down_btn):
            side.addWidget(b)
        side.addStretch(1)

        mid = QHBoxLayout()
        mid.addWidget(self.list, 1)
        mid.addLayout(side)

        self.fit_a4 = QCheckBox("Bilder auf A4-Seiten einpassen (sonst Seite = Bildgröße)")
        self.fit_a4.setChecked(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addLayout(mid, 1)
        lay.addWidget(self.fit_a4)
        lay.addWidget(buttons)

    def _add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Dateien hinzufügen", self.last_dir, OPEN_FILTER)
        if paths:
            self.last_dir = str(Path(paths[0]).parent)
            self.list.add_paths(paths)

    def _remove(self):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))

    def _move(self, delta: int):
        rows = sorted((self.list.row(i) for i in self.list.selectedItems()), reverse=delta > 0)
        if not rows:
            return
        if (delta < 0 and rows[0] == 0) or (delta > 0 and rows[0] == self.list.count() - 1):
            return
        for r in rows:
            item = self.list.takeItem(r)
            self.list.insertItem(r + delta, item)
            item.setSelected(True)

    def _accept(self):
        if self.list.count() == 0:
            return
        self.accept()

    def paths(self) -> list[str]:
        return self.list.paths()


class PageRangeDialog(QDialog):
    """Seitenbereich eingeben, z. B. 1-3, 5."""

    def __init__(self, parent, title: str, label: str, page_count: int, default: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.page_count = page_count
        self.indices: list[int] = []
        self.edit = QLineEdit(default)
        self.edit.setPlaceholderText("z. B. 1-3, 5, 8-")
        self.error = QLabel()
        self.error.setStyleSheet("color: #c5221f")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lbl = QLabel(f"{label}\nDas Dokument hat {page_count} Seite(n).")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)
        lay.addWidget(self.edit)
        lay.addWidget(self.error)
        lay.addWidget(buttons)
        self.resize(380, 0)

    def _accept(self):
        try:
            self.indices = core.parse_page_ranges(self.edit.text(), self.page_count)
        except ValueError as e:
            self.error.setText(str(e))
            return
        self.accept()
