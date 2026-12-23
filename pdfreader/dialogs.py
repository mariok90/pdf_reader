"""Dialoge: Zusammenführen, Seiten wählen, Verkleinern, Unterschriften zeichnen und verwalten."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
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
    QRadioButton,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from . import core

OPEN_FILTER = (
    "Alle unterstützten Dateien ("
    + " ".join(f"*{e}" for e in sorted(core.SUPPORTED_EXTENSIONS))
    + ");;PDF (*.pdf);;Bilder ("
    + " ".join(f"*{e}" for e in sorted(core.IMAGE_EXTENSIONS))
    + ");;Alle Dateien (*.*)"
)
SIG_FILTER = "Bilder (*.png *.jpg *.jpeg *.bmp *.webp);;PNG (*.png);;Alle Dateien (*.*)"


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


class CompressDialog(QDialog):
    """Stufe zum Verkleinern wählen."""

    def __init__(self, parent, current_size: int, level_key: str = "balanced"):
        super().__init__(parent)
        self.setWindowTitle("PDF verkleinern")
        lay = QVBoxLayout(self)
        intro = QLabel(f"Die PDF ist jetzt <b>{core.format_size(current_size)}</b> groß. Wie stark soll sie "
                       "verkleinert werden? Die verkleinerte Fassung wird als neue Datei gespeichert, "
                       "das Original bleibt unverändert.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.group = QButtonGroup(self)
        self.radios: dict[str, QRadioButton] = {}
        for lvl in core.COMPRESS_LEVELS:
            rb = QRadioButton(lvl.label)
            f = rb.font()
            f.setBold(True)
            rb.setFont(f)
            desc = QLabel(lvl.description)
            desc.setWordWrap(True)
            desc.setContentsMargins(24, 0, 0, 6)
            desc.setEnabled(False)  # gedämpfte Schrift, passt in hellem und dunklem Design
            self.group.addButton(rb)
            self.radios[lvl.key] = rb
            lay.addWidget(rb)
            lay.addWidget(desc)
        self.radios.get(level_key, self.radios["balanced"]).setChecked(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Verkleinern")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        # Feste Breite, damit die umbrochenen Beschreibungen ihre volle Höhe bekommen
        self.setFixedWidth(460)
        self.adjustSize()

    def level(self) -> core.CompressLevel:
        for key, rb in self.radios.items():
            if rb.isChecked():
                return core.compress_level(key)
        return core.compress_level("balanced")


# ====================================================================== Unterschriften
def signature_pixmap(data: bytes, size: QSize) -> QPixmap:
    """Vorschaubild einer Unterschrift auf weißem Grund (auch im dunklen Windows-Modus lesbar)."""
    pm = QPixmap(size)
    pm.fill(QColor("white"))
    img = QImage.fromData(data)
    if not img.isNull():
        scaled = img.scaled(size.width() - 6, size.height() - 6, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        p = QPainter(pm)
        p.drawImage((size.width() - scaled.width()) // 2, (size.height() - scaled.height()) // 2, scaled)
        p.end()
    return pm


def signature_icon(data: bytes, size: QSize = QSize(120, 40)) -> QIcon:
    return QIcon(signature_pixmap(data, size))


class SignatureCanvas(QWidget):
    """Fläche, auf der man mit der Maus (oder dem Stift) unterschreibt."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.strokes: list[QPainterPath] = []
        self.pen_width = 3.0
        self.color = QColor("#000000")
        self.setMinimumSize(520, 200)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_StaticContents)

    def clear(self) -> None:
        self.strokes = []
        self.update()

    def is_empty(self) -> bool:
        return not any(s.elementCount() for s in self.strokes)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            path = QPainterPath(e.position())
            path.lineTo(e.position() + QPointF(0.01, 0.01))  # ein Klick ergibt einen Punkt
            self.strokes.append(path)
            self.update()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton and self.strokes:
            self.strokes[-1].lineTo(e.position())
            self.update()

    def _pen(self, scale: float = 1.0) -> QPen:
        pen = QPen(self.color, self.pen_width * scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        p.setPen(QPen(QColor("#9aa0a6"), 1, Qt.PenStyle.DashLine))
        y = self.height() * 0.75
        p.drawLine(QPointF(20, y), QPointF(self.width() - 20, y))
        p.setPen(self._pen())
        for s in self.strokes:
            p.drawPath(s)
        p.end()

    def to_png(self, scale: float = 3.0) -> bytes:
        """Gezeichnete Linien als PNG mit transparentem Hintergrund, eng zugeschnitten."""
        if self.is_empty():
            return b""
        bounds = QRectF()
        for s in self.strokes:
            bounds = bounds.united(s.boundingRect())
        m = self.pen_width
        bounds.adjust(-m, -m, m, m)
        img = QImage(max(1, int(bounds.width() * scale)), max(1, int(bounds.height() * scale)),
                     QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(scale, scale)
        p.translate(-bounds.topLeft())
        p.setPen(self._pen())
        for s in self.strokes:
            p.drawPath(s)
        p.end()
        buf = QByteArray()
        dev = QBuffer(buf)
        dev.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(dev, "PNG")
        dev.close()
        return bytes(buf.data())


class SignatureDrawDialog(QDialog):
    """Unterschrift mit der Maus zeichnen und unter einem Namen speichern."""

    COLORS = [("Schwarz", "#000000"), ("Blau", "#0b3d91")]

    def __init__(self, parent=None, default_name: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Unterschrift zeichnen")
        self.canvas = SignatureCanvas(self)
        self.name = QLineEdit(default_name)
        self.name.setPlaceholderText("z. B. Mario voll, Kürzel …")
        self.color = QComboBox()
        for n, c in self.COLORS:
            self.color.addItem(n, c)
        self.color.currentIndexChanged.connect(self._color_changed)
        clear = QPushButton("Neu zeichnen")
        clear.clicked.connect(self.canvas.clear)
        row = QHBoxLayout()
        row.addWidget(QLabel("Name:"))
        row.addWidget(self.name, 1)
        row.addWidget(QLabel("Farbe:"))
        row.addWidget(self.color)
        row.addWidget(clear)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Speichern")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Mit gedrückter Maustaste auf der Linie unterschreiben."))
        lay.addWidget(self.canvas, 1)
        lay.addLayout(row)
        lay.addWidget(buttons)

    def _color_changed(self, _i):
        self.canvas.color = QColor(self.color.currentData())
        self.canvas.update()

    def _accept(self):
        if self.canvas.is_empty():
            return
        self.accept()

    def png(self) -> bytes:
        return self.canvas.to_png()


def add_signature_from_file(parent, lib: core.SignatureLibrary, remove_white: bool,
                            start_dir: str = "") -> core.SavedSignature | None:
    """Bild wählen und als neue Unterschrift in die Bibliothek übernehmen."""
    path, _ = QFileDialog.getOpenFileName(parent, "Unterschrift-Bild wählen", start_dir, SIG_FILTER)
    if not path:
        return None
    try:
        return lib.add_from_file(path, remove_white, Path(path).stem)
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(parent, "Unterschrift", f"Das Bild konnte nicht gelesen werden.\n{e}")
        return None


def draw_new_signature(parent, lib: core.SignatureLibrary) -> core.SavedSignature | None:
    dlg = SignatureDrawDialog(parent, lib._default_name())
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    return lib.add(dlg.png(), dlg.name.text())


class SignatureManagerDialog(QDialog):
    """Gespeicherte Unterschriften ansehen, hinzufügen, umbenennen, sortieren und löschen."""

    ICON = QSize(180, 60)

    def __init__(self, parent, lib: core.SignatureLibrary, remove_white: bool = True, start_dir: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Unterschriften verwalten")
        self.lib = lib
        self.start_dir = start_dir
        self.chosen_id: str | None = None

        self.list = QListWidget(self)
        self.list.setIconSize(self.ICON)
        self.list.setSpacing(3)
        self.list.itemChanged.connect(self._renamed)
        self.list.itemDoubleClicked.connect(self._use)

        add_img = QPushButton("Aus Bild hinzufügen …")
        add_draw = QPushButton("Zeichnen …")
        rename = QPushButton("Umbenennen")
        up = QPushButton("▲ Nach oben")
        down = QPushButton("▼ Nach unten")
        delete = QPushButton("Löschen")
        add_img.clicked.connect(self._add_image)
        add_draw.clicked.connect(self._add_draw)
        rename.clicked.connect(lambda: self.list.currentItem() and self.list.editItem(self.list.currentItem()))
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(1))
        delete.clicked.connect(self._delete)
        side = QVBoxLayout()
        for b in (add_img, add_draw, rename, up, down, delete):
            side.addWidget(b)
        side.addStretch(1)

        self.remove_white = QCheckBox("Beim Hinzufügen weißen Hintergrund entfernen")
        self.remove_white.setChecked(remove_white)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Diese verwenden")
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Schließen")
        buttons.accepted.connect(lambda: self._use(self.list.currentItem()))
        buttons.rejected.connect(self.reject)

        mid = QHBoxLayout()
        mid.addWidget(self.list, 1)
        mid.addLayout(side)
        hint = QLabel("Deine Unterschriften bleiben gespeichert und stehen beim Unterschreiben zur Auswahl. "
                      "Doppelklick auf eine Unterschrift setzt sie ein.")
        hint.setWordWrap(True)
        lay = QVBoxLayout(self)
        lay.addWidget(hint)
        lay.addLayout(mid, 1)
        lay.addWidget(self.remove_white)
        lay.addWidget(buttons)
        self.resize(560, 420)
        self.reload()

    def reload(self, select: str | None = None) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for e in self.lib.entries():
            it = QListWidgetItem(signature_icon(e.path.read_bytes(), self.ICON), e.name)
            it.setData(Qt.ItemDataRole.UserRole, e.id)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.list.addItem(it)
            if e.id == select:
                self.list.setCurrentItem(it)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)

    def _current_id(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _renamed(self, item: QListWidgetItem):
        self.lib.rename(item.data(Qt.ItemDataRole.UserRole), item.text())

    def _add_image(self):
        e = add_signature_from_file(self, self.lib, self.remove_white.isChecked(), self.start_dir)
        if e:
            self.reload(e.id)

    def _add_draw(self):
        e = draw_new_signature(self, self.lib)
        if e:
            self.reload(e.id)

    def _move(self, step: int):
        sid = self._current_id()
        if sid:
            self.lib.move(sid, step)
            self.reload(sid)

    def _delete(self):
        it = self.list.currentItem()
        if it is None:
            return
        if QMessageBox.question(self, "Unterschrift löschen",
                                f"„{it.text()}“ aus der Liste löschen?\n"
                                "Bereits in PDFs gesetzte Unterschriften bleiben erhalten.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.lib.remove(it.data(Qt.ItemDataRole.UserRole))
        self.reload()

    def _use(self, item):
        if item is None:
            return
        self.chosen_id = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
