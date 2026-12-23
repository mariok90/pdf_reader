"""Drucken und Druckvorschau.

Die Seiten werden mit PyMuPDF in der Auflösung des Druckers (höchstens MAX_DPI) gerendert und auf das
Papier eingepasst. Querformat-Seiten werden auf Wunsch gedreht, damit sie das Hochformat-Papier füllen.
Der obere Teil ist frei von Qt und wird direkt getestet.
"""
from __future__ import annotations

from dataclasses import dataclass

import pymupdf as fitz

MAX_DPI = 300  # mehr bringt beim Drucken nichts, kostet aber Speicher und Zeit

RANGE_ALL = "all"
RANGE_CURRENT = "current"
RANGE_SELECTION = "selection"
RANGE_PAGES = "pages"  # von–bis


def pages_to_print(page_count: int, mode: str, current: int = 0, selected: list[int] | None = None,
                   first: int = 1, last: int = 0) -> list[int]:
    """0-basierte Seitenindizes für den gewählten Druckbereich (first/last 1-basiert wie im Dialog)."""
    if page_count <= 0:
        return []
    if mode == RANGE_CURRENT:
        return [min(max(current, 0), page_count - 1)]
    if mode == RANGE_SELECTION:
        pages = sorted({p for p in (selected or []) if 0 <= p < page_count})
        return pages or [min(max(current, 0), page_count - 1)]
    if mode == RANGE_PAGES and first >= 1:
        last = last if last >= first else first
        return list(range(first - 1, min(last, page_count)))
    return list(range(page_count))


@dataclass
class Placement:
    rotate: bool  # Seite um 90° drehen
    x: float      # Ziel-Rechteck auf dem Papier (in Papier-Einheiten)
    y: float
    w: float
    h: float


def fit_on_paper(page_w: float, page_h: float, paper_w: float, paper_h: float,
                 auto_rotate: bool = True, shrink_only: bool = False) -> Placement:
    """Seite seitenverhältnistreu und zentriert aufs Papier legen.

    auto_rotate: Querformat-Seite auf Hochformat-Papier (und umgekehrt) drehen.
    shrink_only: nur verkleinern, nie vergrößern (Originalgröße, wenn sie passt; Einheiten = Punkte)."""
    rotate = auto_rotate and (page_w > page_h) != (paper_w > paper_h) and page_w != page_h
    w, h = (page_h, page_w) if rotate else (page_w, page_h)
    scale = min(paper_w / w, paper_h / h)
    if shrink_only:
        scale = min(scale, 1.0)
    tw, th = w * scale, h * scale
    return Placement(rotate, (paper_w - tw) / 2, (paper_h - th) / 2, tw, th)


def render_for_print(page: fitz.Page, target_w_px: float, target_h_px: float, rotate: bool) -> fitz.Pixmap:
    """Seite so rendern, dass sie das Ziel-Rechteck (in Druckerpixeln) ausfüllt."""
    pw, ph = (page.rect.height, page.rect.width) if rotate else (page.rect.width, page.rect.height)
    zoom = min(target_w_px / pw, target_h_px / ph)
    zoom = min(zoom, MAX_DPI / 72)
    mat = fitz.Matrix(zoom, zoom)
    if rotate:
        mat = mat * fitz.Matrix(90)
    return page.get_pixmap(matrix=mat, alpha=False, annots=True)


# ============================================================================ Qt-Teil
from PySide6.QtCore import QMarginsF, QRectF, Qt  # noqa: E402,F401
from PySide6.QtGui import QImage, QPageLayout, QPainter  # noqa: E402
from PySide6.QtPrintSupport import (  # noqa: E402
    QAbstractPrintDialog,
    QPrintDialog,
    QPrinter,
    QPrintPreviewDialog,
)
from PySide6.QtWidgets import QApplication, QCheckBox, QWidget  # noqa: E402


def print_pages(printer: QPrinter, doc: fitz.Document, pages: list[int], auto_rotate: bool = True,
                actual_size: bool = False) -> int:
    """Seiten auf `printer` ausgeben. Gibt die Zahl der gedruckten Seiten zurück."""
    if not pages:
        return 0
    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("Drucker konnte nicht gestartet werden.")
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        paper = printer.pageLayout().paintRectPixels(printer.resolution())
        dpi = printer.resolution()
        for n, index in enumerate(pages):
            if n:
                printer.newPage()
            page = doc[index]
            if actual_size:
                # Originalgröße: Seitenmaße in Druckerpixel umrechnen, nur verkleinern, wenn nötig
                scale = dpi / 72
                pl = fit_on_paper(page.rect.width * scale, page.rect.height * scale,
                                  paper.width(), paper.height(), auto_rotate, shrink_only=True)
            else:
                pl = fit_on_paper(page.rect.width, page.rect.height, paper.width(), paper.height(), auto_rotate)
            pix = render_for_print(page, pl.w, pl.h, pl.rotate)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
            painter.drawImage(QRectF(pl.x, pl.y, pl.w, pl.h), img)
            del img, pix
            QApplication.processEvents()  # Oberfläche bei langen Dokumenten nicht einfrieren
    finally:
        painter.end()
    return len(pages)


def _range_from_dialog(dlg: QPrintDialog, printer: QPrinter, page_count: int, current: int,
                       selected: list[int]) -> list[int]:
    mode = {
        QAbstractPrintDialog.PrintRange.CurrentPage: RANGE_CURRENT,
        QAbstractPrintDialog.PrintRange.Selection: RANGE_SELECTION,
        QAbstractPrintDialog.PrintRange.PageRange: RANGE_PAGES,
    }.get(dlg.printRange(), RANGE_ALL)
    return pages_to_print(page_count, mode, current, selected, printer.fromPage(), printer.toPage())


def _new_printer(doc: fitz.Document, title: str) -> QPrinter:
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setDocName(title)
    # Ausrichtung nach der ersten Seite vorschlagen
    if doc.page_count and doc[0].rect.width > doc[0].rect.height:
        printer.setPageOrientation(QPageLayout.Orientation.Landscape)
    return printer


def print_dialog(parent: QWidget, doc: fitz.Document, title: str, current: int,
                 selected: list[int]) -> int:
    """Druckdialog zeigen und drucken. Gibt die Zahl gedruckter Seiten zurück (0 = abgebrochen)."""
    printer = _new_printer(doc, title)
    dlg = QPrintDialog(printer, parent)
    dlg.setWindowTitle("Drucken")
    dlg.setMinMax(1, max(1, doc.page_count))
    printer.setFromTo(1, max(1, doc.page_count))
    options = (QAbstractPrintDialog.PrintDialogOption.PrintPageRange
               | QAbstractPrintDialog.PrintDialogOption.PrintCurrentPage
               | QAbstractPrintDialog.PrintDialogOption.PrintToFile
               | QAbstractPrintDialog.PrintDialogOption.PrintShowPageSize
               | QAbstractPrintDialog.PrintDialogOption.PrintCollateCopies)
    if len(selected) > 1:
        options |= QAbstractPrintDialog.PrintDialogOption.PrintSelection
    dlg.setOptions(options)
    if dlg.exec() != QPrintDialog.DialogCode.Accepted:
        return 0
    pages = _range_from_dialog(dlg, printer, doc.page_count, current, selected)
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        return print_pages(printer, doc, pages)
    finally:
        QApplication.restoreOverrideCursor()


class PreviewDialog(QPrintPreviewDialog):
    """Druckvorschau mit Schalter „Originalgröße“; druckt direkt daraus."""

    def __init__(self, doc: fitz.Document, title: str, pages: list[int], parent: QWidget | None = None):
        self.printer = _new_printer(doc, title)
        super().__init__(self.printer, parent)
        self.setWindowTitle(f"Druckvorschau – {title}")
        self.doc, self.pages = doc, pages
        self.actual_size = QCheckBox("Originalgröße (nicht vergrößern)", self)
        self.actual_size.setToolTip("Seiten in echter Größe drucken; zu große Seiten werden trotzdem eingepasst")
        self.actual_size.toggled.connect(lambda _on: self._refresh())
        from PySide6.QtWidgets import QToolBar
        bar = self.findChild(QToolBar)
        if bar is not None:
            bar.addSeparator()
            bar.addWidget(self.actual_size)
        self.paintRequested.connect(self._paint)
        self.resize(900, 800)

    def _refresh(self) -> None:
        from PySide6.QtPrintSupport import QPrintPreviewWidget
        w = self.findChild(QPrintPreviewWidget)
        if w is not None:
            w.updatePreview()

    def _paint(self, printer: QPrinter) -> None:
        print_pages(printer, self.doc, self.pages, actual_size=self.actual_size.isChecked())
