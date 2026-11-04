"""Hauptfenster des PDF-Readers."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import __version__, core
from .dialogs import OPEN_FILTER, MergeDialog, PageRangeDialog
from .viewer import PdfView, render_page

APP_NAME = "PDF-Reader"
THUMB_WIDTH = 110
UNDO_LIMIT = 25
SIG_FILTER = "Bilder (*.png *.jpg *.jpeg *.bmp *.webp);;PNG (*.png);;Alle Dateien (*.*)"


class _ThumbDelegate(QStyledItemDelegate):
    """Seitenzahl unter dem Vorschaubild statt daneben."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.decorationPosition = QStyleOptionViewItem.Position.Top
        option.displayAlignment = Qt.AlignmentFlag.AlignHCenter


class ThumbList(QListWidget):
    """Seitenvorschau links; Mehrfachauswahl, Umsortieren per Drag & Drop."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.ListMode)
        self.setIconSize(QSize(THUMB_WIDTH, int(THUMB_WIDTH * 1.42)))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSpacing(4)
        self.setUniformItemSizes(False)
        self.setMinimumWidth(THUMB_WIDTH + 60)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setItemDelegate(_ThumbDelegate(self))

    def selected_pages(self) -> list[int]:
        return sorted(self.row(i) for i in self.selectedItems())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("PrivatePDF", "PDFReader")
        self.doc: fitz.Document | None = None
        self.path: Path | None = None
        self.dirty = False
        self._undo: list[bytes] = []
        self._thumb_queue: list[int] = []
        self._sig_bytes: bytes | None = None

        self.view = PdfView(self)
        self.view.currentPageChanged.connect(self._on_page_changed)
        self.view.zoomChanged.connect(self._on_zoom_changed)
        self.view.filesDropped.connect(self._on_files_dropped)

        self.thumbs = ThumbList(self)
        self.thumbs.itemClicked.connect(lambda it: self.view.go_to_page(self.thumbs.row(it)))
        self.thumbs.customContextMenuRequested.connect(self._thumb_menu)
        self.thumbs.model().rowsMoved.connect(lambda *a: QTimer.singleShot(0, self._apply_thumb_order))

        self._thumb_timer = QTimer(self)
        self._thumb_timer.setInterval(0)
        self._thumb_timer.timeout.connect(self._render_thumb_batch)

        self.sig_bar = self._build_signature_bar()

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self.sig_bar)
        rl.addWidget(self.view, 1)

        splitter = QSplitter(self)
        splitter.addWidget(self.thumbs)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([THUMB_WIDTH + 70, 900])
        self.setCentralWidget(splitter)

        self._build_actions()
        self._build_status()
        self._update_ui()

        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        else:
            self.resize(1200, 850)
        self.setAcceptDrops(True)

    # ================================================================== UI-Aufbau
    def _act(self, text, slot, shortcut=None, tip=None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        return a

    def _build_actions(self):
        A = self._act
        self.a_open = A("Öffnen …", self.open_dialog, QKeySequence.StandardKey.Open)
        self.a_save = A("Speichern", self.save, QKeySequence.StandardKey.Save)
        self.a_save_as = A("Speichern unter …", self.save_as, "Ctrl+Shift+S")
        self.a_close = A("Schließen", self.close_document, "Ctrl+W")
        self.a_quit = A("Beenden", self.close, "Ctrl+Q")

        self.a_merge = A("Neue PDF zusammenstellen …", self.merge_dialog, "Ctrl+M",
                         "Mehrere PDFs und Bilder zu einer neuen PDF zusammenführen")
        self.a_append = A("Dateien einfügen …", self.append_dialog, "Ctrl+I",
                          "PDFs oder Bilder hinter der aktuellen Seite einfügen")
        self.a_delete = A("Seiten löschen", self.delete_selected, QKeySequence.StandardKey.Delete,
                          "Markierte Seiten löschen (Seitenleiste links)")
        self.a_delete_range = A("Seiten löschen (Bereich) …", self.delete_range)
        self.a_extract = A("Seiten als neue PDF speichern …", self.extract_dialog, "Ctrl+E",
                           "Ausgewählte Seiten in eine eigene PDF speichern")
        self.a_split = A("In Einzelseiten aufteilen …", self.split_dialog, None,
                         "Jede Seite als eigene PDF in einen Ordner speichern")
        self.a_rot_l = A("Nach links drehen", lambda: self.rotate_selected(-90), "Ctrl+Shift+L")
        self.a_rot_r = A("Nach rechts drehen", lambda: self.rotate_selected(90), "Ctrl+Shift+R")
        self.a_undo = A("Rückgängig", self.undo, QKeySequence.StandardKey.Undo)

        self.a_sign = A("Unterschrift einfügen", self.start_signature, "Ctrl+U",
                        "Unterschrift (PNG) auf die Seite setzen")
        self.a_sign_choose = A("Unterschrift-Bild wählen …", self.choose_signature)

        self.a_zoom_in = A("Vergrößern", self.view.zoom_in, QKeySequence.StandardKey.ZoomIn)
        self.a_zoom_out = A("Verkleinern", self.view.zoom_out, QKeySequence.StandardKey.ZoomOut)
        self.a_fit_w = A("Seitenbreite", self.view.fit_width, "Ctrl+2")
        self.a_fit_p = A("Ganze Seite", self.view.fit_page, "Ctrl+1")
        self.a_100 = A("100 %", lambda: self.view.set_zoom(1.0), "Ctrl+0")
        self.a_prev = A("Vorherige Seite", lambda: self.view.go_to_page(self.view.current_page() - 1), "PgUp")
        self.a_next = A("Nächste Seite", lambda: self.view.go_to_page(self.view.current_page() + 1), "PgDown")
        self.a_first = A("Erste Seite", lambda: self.view.go_to_page(0), "Ctrl+Home")
        self.a_last = A("Letzte Seite", lambda: self.view.go_to_page(10 ** 6), "Ctrl+End")

        # Kurze Beschriftungen für die Werkzeugleiste
        for a, t in ((self.a_merge, "Neue PDF"), (self.a_append, "Einfügen"),
                     (self.a_extract, "Seiten speichern"), (self.a_delete, "Löschen"),
                     (self.a_rot_l, "⟲ Drehen"), (self.a_rot_r, "⟳ Drehen"),
                     (self.a_sign, "✍ Unterschrift"), (self.a_zoom_out, "−"), (self.a_zoom_in, "+"),
                     (self.a_fit_w, "Breite"), (self.a_undo, "↶ Rückgängig")):
            a.setIconText(t)

        mb = self.menuBar()
        m = mb.addMenu("&Datei")
        m.addActions([self.a_open, self.a_save, self.a_save_as])
        self.recent_menu = m.addMenu("Zuletzt geöffnet")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_close, self.a_quit])

        m = mb.addMenu("&Bearbeiten")
        m.addAction(self.a_undo)
        m.addSeparator()
        m.addActions([self.a_delete, self.a_delete_range, self.a_rot_l, self.a_rot_r])

        m = mb.addMenu("&Seiten")
        m.addActions([self.a_merge, self.a_append])
        m.addSeparator()
        m.addActions([self.a_extract, self.a_split])

        m = mb.addMenu("&Unterschrift")
        m.addActions([self.a_sign, self.a_sign_choose])

        m = mb.addMenu("&Ansicht")
        m.addActions([self.a_zoom_in, self.a_zoom_out, self.a_100, self.a_fit_w, self.a_fit_p])
        m.addSeparator()
        m.addActions([self.a_first, self.a_prev, self.a_next, self.a_last])

        m = mb.addMenu("&Hilfe")
        m.addAction(self._act("Über …", self._about))

        tb = QToolBar("Werkzeuge", self)
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(tb)
        tb.addActions([self.a_open, self.a_save])
        tb.addSeparator()
        tb.addActions([self.a_merge, self.a_append, self.a_extract, self.a_delete])
        tb.addSeparator()
        tb.addActions([self.a_rot_l, self.a_rot_r, self.a_undo])
        tb.addSeparator()
        tb.addAction(self.a_sign)
        tb.addSeparator()
        tb.addActions([self.a_zoom_out, self.a_zoom_in, self.a_fit_w])

        self._edit_actions = [self.a_save, self.a_save_as, self.a_close, self.a_append, self.a_delete,
                              self.a_delete_range, self.a_extract, self.a_split, self.a_rot_l,
                              self.a_rot_r, self.a_sign, self.a_zoom_in, self.a_zoom_out, self.a_fit_w,
                              self.a_fit_p, self.a_100, self.a_prev, self.a_next, self.a_first,
                              self.a_last]

    def _build_status(self):
        sb = self.statusBar()
        self.page_spin = QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.valueChanged.connect(lambda v: self.view.go_to_page(v - 1))
        self.page_total = QLabel("/ 0")
        self.zoom_label = QLabel("100 %")
        self.zoom_label.setMinimumWidth(60)
        sb.addPermanentWidget(QLabel("Seite"))
        sb.addPermanentWidget(self.page_spin)
        sb.addPermanentWidget(self.page_total)
        sb.addPermanentWidget(self.zoom_label)

    def _build_signature_bar(self) -> QFrame:
        bar = QFrame(self)
        bar.setObjectName("sigbar")
        bar.setStyleSheet("#sigbar { background: #e8f0fe; border-bottom: 1px solid #aecbfa; }")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lbl = QLabel("<b>Unterschrift platzieren:</b> Bild verschieben, an der blauen Ecke ziehen "
                     "für die Größe. Mit <b>Enter</b> fest einfügen, <b>Esc</b> bricht ab.")
        lbl.setWordWrap(True)
        self.sig_white = QCheckBox("Weißen Hintergrund entfernen")
        self.sig_white.setChecked(self.settings.value("sig_remove_white", True, type=bool))
        self.sig_white.toggled.connect(self._sig_white_toggled)
        other = QPushButton("Anderes Bild …")
        other.clicked.connect(self.choose_signature)
        ok = QPushButton("Einfügen")
        ok.setDefault(True)
        ok.clicked.connect(self.apply_signature)
        cancel = QPushButton("Abbrechen")
        cancel.clicked.connect(self.cancel_signature)
        lay.addWidget(lbl, 1)
        lay.addWidget(self.sig_white)
        lay.addWidget(other)
        lay.addWidget(ok)
        lay.addWidget(cancel)
        bar.hide()

        self._sc_enter = [QShortcut(QKeySequence(k), self) for k in ("Return", "Enter")]
        for sc in self._sc_enter:
            sc.activated.connect(self.apply_signature)
        self._sc_esc = QShortcut(QKeySequence("Escape"), self)
        self._sc_esc.activated.connect(self.cancel_signature)
        for sc in self._sc_enter + [self._sc_esc]:
            sc.setEnabled(False)
        return bar

    # ================================================================== Zustand
    def _update_ui(self):
        has = self.doc is not None
        for a in self._edit_actions:
            a.setEnabled(has)
        self.a_undo.setEnabled(bool(self._undo))
        name = self.path.name if self.path else ("Unbenannt" if has else "")
        star = " *" if self.dirty else ""
        self.setWindowTitle(f"{name}{star} – {APP_NAME}" if has else APP_NAME)
        n = self.doc.page_count if has else 0
        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(max(1, n))
        self.page_spin.setValue(self.view.current_page() + 1 if has else 1)
        self.page_spin.blockSignals(False)
        self.page_spin.setEnabled(has)
        self.page_total.setText(f"/ {n}")

    def _on_page_changed(self, i: int):
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(i + 1)
        self.page_spin.blockSignals(False)
        if 0 <= i < self.thumbs.count() and not self.thumbs.item(i).isSelected():
            self.thumbs.blockSignals(True)
            self.thumbs.setCurrentRow(i)
            self.thumbs.blockSignals(False)
            self.thumbs.scrollToItem(self.thumbs.item(i))

    def _on_zoom_changed(self, z: float):
        self.zoom_label.setText(f"{round(z * 100)} %")

    def _set_document(self, doc: fitz.Document | None, path: Path | None, dirty=False):
        self.cancel_signature()
        if self.doc is not None and self.doc is not doc:
            self.doc.close()
        self.doc = doc
        self.path = path
        self.dirty = dirty
        self._undo.clear()
        self.view.set_document(doc)
        self._rebuild_thumbs()
        if doc is not None:
            QTimer.singleShot(0, self.view.fit_width)
        self._update_ui()

    def _changed(self, pages: list[int] | None = None):
        """Nach jeder Bearbeitung aufrufen."""
        self.dirty = True
        self.view.refresh(pages)
        if pages is None:
            self._rebuild_thumbs()
        else:
            for p in pages:
                self._render_thumb(p)
        self._update_ui()

    def _push_undo(self):
        self._undo.append(core.snapshot(self.doc))
        del self._undo[:-UNDO_LIMIT]

    def undo(self):
        if not self._undo or self.doc is None:
            return
        self.cancel_signature()
        old = self.doc
        self.doc = core.restore(self._undo.pop())
        old.close()
        self.view.set_document(self.doc, keep_position=True)
        self.dirty = True
        self._rebuild_thumbs()
        self._update_ui()

    # ================================================================== Vorschaubilder
    def _rebuild_thumbs(self):
        self._thumb_timer.stop()
        self.thumbs.blockSignals(True)
        self.thumbs.clear()
        if self.doc is not None:
            placeholder = QPixmap(THUMB_WIDTH, int(THUMB_WIDTH * 1.41))
            placeholder.fill(Qt.GlobalColor.white)
            for i in range(self.doc.page_count):
                it = QListWidgetItem(QIcon(placeholder), str(i + 1))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.thumbs.addItem(it)
            self._thumb_queue = list(range(self.doc.page_count))
            self._thumb_timer.start()
        self.thumbs.blockSignals(False)

    def _render_thumb(self, i: int):
        if self.doc is None or i >= self.thumbs.count():
            return
        page = self.doc[i]
        img = render_page(page, THUMB_WIDTH / page.rect.width)
        self.thumbs.item(i).setIcon(QIcon(QPixmap.fromImage(img)))

    def _render_thumb_batch(self):
        for _ in range(4):
            if not self._thumb_queue:
                self._thumb_timer.stop()
                return
            self._render_thumb(self._thumb_queue.pop(0))

    def _apply_thumb_order(self):
        """Nach Drag & Drop in der Seitenleiste die Seiten im Dokument umsortieren."""
        if self.doc is None:
            return
        order = [int(self.thumbs.item(r).text()) - 1 for r in range(self.thumbs.count())]
        if order == list(range(self.doc.page_count)):
            return
        self._push_undo()
        core.reorder_pages(self.doc, order)
        self._changed()

    def _thumb_menu(self, pos):
        if self.doc is None:
            return
        m = QMenu(self)
        m.addActions([self.a_delete, self.a_extract, self.a_rot_l, self.a_rot_r])
        m.exec(self.thumbs.mapToGlobal(pos))

    def _target_pages(self) -> list[int]:
        """Markierte Seiten, sonst die aktuelle Seite."""
        sel = self.thumbs.selected_pages()
        return sel or [self.view.current_page()]

    # ================================================================== Datei
    def _ask_save_changes(self) -> bool:
        """True = weitermachen, False = abbrechen."""
        if not self.dirty or self.doc is None:
            return True
        r = QMessageBox.question(
            self, APP_NAME, "Das Dokument wurde geändert. Änderungen speichern?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel)
        if r == QMessageBox.StandardButton.Save:
            return self.save()
        return r == QMessageBox.StandardButton.Discard

    def _last_dir(self) -> str:
        return self.settings.value("last_dir", str(Path.home()))

    def _remember_dir(self, p):
        self.settings.setValue("last_dir", str(Path(p).parent))

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Datei öffnen", self._last_dir(), OPEN_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> bool:
        if not self._ask_save_changes():
            return False
        p = Path(path)
        try:
            doc = self._open_with_password(p)
        except Exception as e:  # noqa: BLE001
            self._error(f"„{p.name}“ konnte nicht geöffnet werden.", e)
            return False
        if doc is None:
            return False
        self._remember_dir(p)
        self._add_recent(p)
        is_pdf = p.suffix.lower() == ".pdf"
        self._set_document(doc, p if is_pdf else None, dirty=not is_pdf)
        return True

    def _open_with_password(self, p: Path) -> fitz.Document | None:
        password = None
        while True:
            try:
                return core.open_pdf(p, password)
            except core.PasswordRequired:
                prompt = ("Passwort falsch. Bitte erneut eingeben:" if password is not None
                          else f"„{p.name}“ ist passwortgeschützt. Passwort:")
                password, ok = QInputDialog.getText(self, "Passwort", prompt, QLineEdit.EchoMode.Password)
                if not ok:
                    return None

    def save(self) -> bool:
        if self.doc is None:
            return False
        if self.path is None:
            return self.save_as()
        return self._save_to(self.path)

    def save_as(self) -> bool:
        if self.doc is None:
            return False
        start = str(self.path) if self.path else str(Path(self._last_dir()) / "Dokument.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Speichern unter", start, "PDF (*.pdf)")
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        return self._save_to(Path(path))

    def _save_to(self, path: Path) -> bool:
        try:
            core.save_pdf(self.doc, path)
        except Exception as e:  # noqa: BLE001
            self._error("Speichern fehlgeschlagen.", e)
            return False
        self.path = path
        self.dirty = False
        self._remember_dir(path)
        self._add_recent(path)
        self._update_ui()
        self.statusBar().showMessage(f"Gespeichert: {path}", 5000)
        return True

    def close_document(self):
        if self._ask_save_changes():
            self._set_document(None, None)

    def _add_recent(self, p: Path):
        recent = [r for r in self.settings.value("recent", [], type=list) if r != str(p)]
        recent.insert(0, str(p))
        self.settings.setValue("recent", recent[:10])

    def _fill_recent(self):
        self.recent_menu.clear()
        recent = [r for r in self.settings.value("recent", [], type=list) if Path(r).exists()]
        if not recent:
            a = self.recent_menu.addAction("(keine)")
            a.setEnabled(False)
        for r in recent:
            self.recent_menu.addAction(r, lambda r=r: self.open_path(r))

    def _on_files_dropped(self, paths: list[str]):
        paths = [p for p in paths if Path(p).suffix.lower() in core.SUPPORTED_EXTENSIONS]
        if not paths:
            return
        if self.doc is None and len(paths) == 1:
            self.open_path(paths[0])
            return
        if self.doc is None:
            self.merge_dialog(paths)
            return
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setText(f"{len(paths)} Datei(en) abgelegt. Was möchtest du tun?")
        b_insert = box.addButton("In dieses Dokument einfügen", QMessageBox.ButtonRole.AcceptRole)
        b_open = box.addButton("Öffnen" if len(paths) == 1 else "Neue PDF zusammenstellen",
                               QMessageBox.ButtonRole.ActionRole)
        box.addButton("Abbrechen", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b_insert:
            self._append(paths, fit_a4=True)
        elif box.clickedButton() is b_open:
            if len(paths) == 1:
                self.open_path(paths[0])
            else:
                self.merge_dialog(paths)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self._on_files_dropped([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # ================================================================== Seiten
    def merge_dialog(self, initial=None):
        if initial is None and self.path is not None and not self.dirty:
            initial = [str(self.path)]
        dlg = MergeDialog(self, initial_paths=initial)
        dlg.last_dir = self._last_dir()
        if not dlg.exec():
            return
        if not self._ask_save_changes():
            return
        try:
            doc = core.merge_files(dlg.paths(), dlg.fit_a4.isChecked())
        except core.PasswordRequired as e:
            self._error(f"„{Path(str(e)).name}“ ist passwortgeschützt. Bitte erst öffnen und "
                        "ohne Passwort speichern.")
            return
        except Exception as e:  # noqa: BLE001
            self._error("Zusammenführen fehlgeschlagen.", e)
            return
        self._set_document(doc, None, dirty=True)
        self.statusBar().showMessage(
            f"Neue PDF mit {doc.page_count} Seiten erstellt – noch nicht gespeichert (Strg+S).", 8000)

    def append_dialog(self):
        if self.doc is None:
            return
        dlg = MergeDialog(self, title="Dateien einfügen", ok_text="Einfügen")
        dlg.last_dir = self._last_dir()
        if dlg.exec():
            self._append(dlg.paths(), dlg.fit_a4.isChecked())

    def _append(self, paths, fit_a4: bool):
        at = self.view.current_page() + 1
        self._push_undo()
        try:
            core.append_files(self.doc, paths, fit_a4, at=at)
        except Exception as e:  # noqa: BLE001
            self._undo.pop()
            self._error("Einfügen fehlgeschlagen.", e)
            return
        self._changed()
        self.view.go_to_page(at)

    def delete_selected(self):
        if self.doc is None:
            return
        pages = self._target_pages()
        self._delete(pages)

    def delete_range(self):
        if self.doc is None:
            return
        dlg = PageRangeDialog(self, "Seiten löschen", "Welche Seiten sollen gelöscht werden?",
                              self.doc.page_count, core.format_page_ranges(self._target_pages()))
        if dlg.exec():
            self._delete(dlg.indices)

    def _delete(self, pages):
        try:
            if len(set(pages)) >= self.doc.page_count:
                raise ValueError("Es kann nicht jede Seite gelöscht werden – mindestens eine muss übrig bleiben.")
            self._push_undo()
            core.delete_pages(self.doc, pages)
        except ValueError as e:
            self._error(str(e))
            return
        self._changed()
        self.statusBar().showMessage(f"{len(set(pages))} Seite(n) gelöscht. Rückgängig mit Strg+Z.", 5000)

    def rotate_selected(self, deg: int):
        if self.doc is None:
            return
        pages = self._target_pages()
        self._push_undo()
        core.rotate_pages(self.doc, pages, deg)
        self._changed()

    def extract_dialog(self):
        if self.doc is None:
            return
        dlg = PageRangeDialog(self, "Seiten als neue PDF speichern",
                              "Welche Seiten sollen in die neue PDF?", self.doc.page_count,
                              core.format_page_ranges(self._target_pages()))
        if not dlg.exec():
            return
        stem = self.path.stem if self.path else "Dokument"
        start = str(Path(self._last_dir()) / f"{stem}_Auszug.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Neue PDF speichern", start, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            out = core.extract_pages(self.doc, dlg.indices)
            core.save_pdf(out, path)
            out.close()
        except Exception as e:  # noqa: BLE001
            self._error("Speichern fehlgeschlagen.", e)
            return
        self._remember_dir(path)
        self.statusBar().showMessage(f"{len(dlg.indices)} Seite(n) gespeichert: {path}", 6000)

    def split_dialog(self):
        if self.doc is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Zielordner für die Einzelseiten", self._last_dir())
        if not folder:
            return
        stem = self.path.stem if self.path else "Dokument"
        try:
            files = core.split_into_single_pages(self.doc, folder, stem)
        except Exception as e:  # noqa: BLE001
            self._error("Aufteilen fehlgeschlagen.", e)
            return
        QMessageBox.information(self, APP_NAME, f"{len(files)} PDF-Dateien gespeichert in:\n{folder}")

    # ================================================================== Unterschrift
    def _load_signature_bytes(self) -> bytes | None:
        path = self.settings.value("signature_path", "")
        if not path or not Path(path).exists():
            return None
        try:
            return core.load_signature(path, self.sig_white.isChecked())
        except Exception as e:  # noqa: BLE001
            self._error("Unterschrift-Bild konnte nicht gelesen werden.", e)
            return None

    def choose_signature(self):
        start = self.settings.value("signature_path", "") or self._last_dir()
        path, _ = QFileDialog.getOpenFileName(self, "Unterschrift-Bild wählen", start, SIG_FILTER)
        if not path:
            return
        self.settings.setValue("signature_path", path)
        if self.doc is not None:
            self.start_signature()

    def start_signature(self):
        if self.doc is None:
            return
        data = self._load_signature_bytes()
        if data is None:
            QMessageBox.information(self, APP_NAME,
                                    "Bitte einmalig ein Bild deiner Unterschrift wählen (am besten PNG "
                                    "mit transparentem oder weißem Hintergrund). Es wird für das nächste "
                                    "Mal gespeichert.")
            path, _ = QFileDialog.getOpenFileName(self, "Unterschrift-Bild wählen", self._last_dir(), SIG_FILTER)
            if not path:
                return
            self.settings.setValue("signature_path", path)
            data = self._load_signature_bytes()
            if data is None:
                return
        width = float(self.settings.value("sig_width", 160))
        # Bisherige Position beibehalten, wenn nur das Bild/der Hintergrund gewechselt wird
        prev = self.view._signature_page_rect()
        self.view.start_signature(data, width)
        if prev is not None:
            page, rect = prev
            pm = self.view.signature.pixmap()
            rect.y1 = rect.y0 + rect.width * pm.height() / max(1, pm.width())
            self.view._place_signature(page, rect)
        self.sig_bar.show()
        for sc in self._sc_enter + [self._sc_esc]:
            sc.setEnabled(True)
        self.view.setFocus()

    def _sig_white_toggled(self, checked: bool):
        self.settings.setValue("sig_remove_white", checked)
        if self.view.signature is not None:
            self.start_signature()

    def apply_signature(self):
        if self.view.signature is None or self.doc is None:
            return
        page, rect, data = self.view.take_signature()
        self._end_signature_mode()
        self.settings.setValue("sig_width", rect.width)
        self._push_undo()
        try:
            core.stamp_image(self.doc, page, rect, data)
        except Exception as e:  # noqa: BLE001
            self._undo.pop()
            self._error("Unterschrift konnte nicht eingefügt werden.", e)
            return
        self._changed([page])
        self.statusBar().showMessage(
            f"Unterschrift auf Seite {page + 1} eingefügt. Speichern mit Strg+S oder Strg+Umschalt+S.", 8000)

    def cancel_signature(self):
        self.view.cancel_signature()
        self._end_signature_mode()

    def _end_signature_mode(self):
        self.sig_bar.hide()
        for sc in self._sc_enter + [self._sc_esc]:
            sc.setEnabled(False)

    # ================================================================== Sonstiges
    def _error(self, text: str, exc: Exception | None = None):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(text)
        if exc is not None:
            box.setInformativeText(str(exc))
            box.setDetailedText("".join(traceback.format_exception(exc)))
        box.exec()

    def _about(self):
        QMessageBox.about(self, APP_NAME,
                          f"<b>{APP_NAME}</b> {__version__}<br>Privater PDF-Reader und -Editor.<br>"
                          f"PyMuPDF {fitz.VersionBind} · Qt (PySide6)")

    def closeEvent(self, event):
        if not self._ask_save_changes():
            event.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        event.accept()


def main(argv=None):
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("PrivatePDF")
    win = MainWindow()
    win.show()
    files = [a for a in argv[1:] if not a.startswith("-")]
    if files:
        QTimer.singleShot(0, lambda: win.open_path(files[0]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
