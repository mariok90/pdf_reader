"""Texterkennung im Hauptfenster: Seiten wählen, im Hintergrund erkennen, Fortschritt zeigen."""
from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QLabel,
                               QLineEdit, QMessageBox, QProgressDialog, QRadioButton, QVBoxLayout)

from . import core, ocr


class OcrDialog(QDialog):
    """Welche Seiten sollen erkannt werden?"""

    def __init__(self, parent, page_count: int, current: int, selected: list[int], engine_name: str):
        super().__init__(parent)
        self.setWindowTitle("Text erkennen (OCR)")
        self.page_count = page_count
        self.indices: list[int] = []
        lay = QVBoxLayout(self)
        intro = QLabel("Macht den Text in eingescannten Seiten durchsuchbar und kopierbar. "
                       "Die Seiten sehen danach genauso aus wie vorher.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.r_all = QRadioButton(f"Alle Seiten ({page_count})")
        self.r_current = QRadioButton(f"Aktuelle Seite ({current + 1})")
        self.r_range = QRadioButton("Seiten:")
        self.group = QButtonGroup(self)
        for r in (self.r_all, self.r_current, self.r_range):
            self.group.addButton(r)
            lay.addWidget(r)
        self.edit = QLineEdit(core.format_page_ranges(selected) if len(selected) > 1 else "")
        self.edit.setPlaceholderText("z. B. 1-3, 5, 8-")
        self.edit.textEdited.connect(lambda _t: self.r_range.setChecked(True))
        lay.addWidget(self.edit)
        (self.r_range if len(selected) > 1 else self.r_all).setChecked(True)
        self.current = current

        self.skip = QCheckBox("Seiten überspringen, die schon Text haben")
        self.skip.setChecked(True)
        self.skip.setToolTip("Seiten mit echtem Text (keine Scans) bleiben unverändert.")
        lay.addWidget(self.skip)

        note = QLabel(f"Erkannt wird mit der {engine_name}, Deutsch und Englisch.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.error = QLabel()
        self.error.setStyleSheet("color: #c5221f")
        lay.addWidget(self.error)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Text erkennen")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(420, 0)

    def _accept(self):
        if self.r_all.isChecked():
            self.indices = list(range(self.page_count))
        elif self.r_current.isChecked():
            self.indices = [self.current]
        else:
            try:
                self.indices = core.parse_page_ranges(self.edit.text(), self.page_count)
            except ValueError as e:
                self.error.setText(str(e))
                return
        self.accept()


def _no_engine_text() -> str:
    if sys.platform == "win32":
        return ("Für die Texterkennung braucht Windows ein Sprachpaket mit Texterkennung.\n\n"
                "Einstellungen → Zeit und Sprache → Sprache und Region → bei „Deutsch“ auf „…“ → "
                "Sprachoptionen → „Optische Zeichenerkennung“ herunterladen. Danach die App neu starten.")
    if sys.platform == "darwin":
        return "Die Texterkennung von macOS ist auf diesem Mac nicht verfügbar (benötigt macOS 10.15 oder neuer)."
    return "Es wurde keine Texterkennung gefunden. Bitte Tesseract mit deutschen Sprachdaten installieren."


def run_ocr(win) -> None:
    """Texterkennung für das Dokument im Hauptfenster `win` (MainWindow)."""
    if win.doc is None:
        return
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        eng = ocr.engine()
    finally:
        QApplication.restoreOverrideCursor()
    if eng is None:
        box = QMessageBox(QMessageBox.Icon.Warning, "Texterkennung nicht verfügbar", _no_engine_text(),
                          QMessageBox.StandardButton.Ok, win)
        box.setDetailedText(ocr.engine_error())
        box.exec()
        return

    selected = win._target_pages()
    dlg = OcrDialog(win, win.doc.page_count, win.view.current_page(), selected, eng.name)
    if not dlg.exec():
        return
    pages = dlg.indices
    if dlg.skip.isChecked() and all(ocr.page_has_text(win.doc[i]) for i in pages):
        QMessageBox.information(win, "Text erkennen",
                                "Die gewählten Seiten haben schon Text, eine Texterkennung ist nicht nötig.\n\n"
                                "Soll trotzdem erkannt werden, den Haken bei „Seiten überspringen, "
                                "die schon Text haben“ entfernen.")
        return

    win._push_undo()
    prog = QProgressDialog("Text wird erkannt …", "Abbrechen", 0, len(pages), win)
    prog.setWindowTitle("Text erkennen")
    prog.setWindowModality(Qt.WindowModality.WindowModal)
    prog.setMinimumDuration(0)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    prog.setValue(0)

    def progress(n: int, total: int, page: int) -> bool:
        prog.setValue(n)
        prog.setLabelText(f"Seite {page + 1} wird erkannt … ({n + 1} von {total})")
        QApplication.processEvents()
        return not prog.wasCanceled()

    pool = ThreadPoolExecutor(max_workers=1)

    def in_background(fn):
        """Erkennung im Hintergrund, die Oberfläche bleibt bedienbar (Abbrechen-Knopf)."""
        fut = pool.submit(fn)
        while not fut.done():
            QApplication.processEvents()
            time.sleep(0.02)
        return fut.result()

    error = None
    result = None
    try:
        result = ocr.recognize_pages(win.doc, pages, eng, skip_text_pages=dlg.skip.isChecked(),
                                     progress=progress, run=in_background)
    except Exception as e:  # Fehler der Erkennung: bereits erkannte Seiten bleiben erhalten
        error = e
    finally:
        pool.shutdown(wait=False)
        prog.close()

    done = result.pages_done if result else []
    if done:
        win._changed(done)
    elif win._undo:
        win._undo.pop()  # nichts geändert

    if error is not None:
        QMessageBox.warning(win, "Text erkennen", f"Die Texterkennung ist fehlgeschlagen:\n{error}"
                            + (f"\n\n{len(done)} Seite(n) wurden vorher schon erkannt." if done else ""))
        return
    if not done:
        if result and len(result.pages_skipped) == 0:
            win.statusBar().showMessage("Texterkennung abgebrochen.", 4000)
        return
    words = result.words
    msg = f"Text auf {len(done)} Seite(n) erkannt ({words} Wörter)."
    if result.pages_skipped:
        msg += f" {len(result.pages_skipped)} Seite(n) hatten schon Text."
    if words == 0:
        msg = f"Auf {len(done)} Seite(n) wurde kein Text gefunden."
    win.statusBar().showMessage(msg + " Jetzt durchsuchen oder markieren; Speichern nicht vergessen.", 10000)
