"""Drucken: Seitenauswahl, Einpassen, Ausgabe über einen PDF-„Drucker“ (ohne echten Drucker)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf as fitz
import pytest
from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QPageLayout, QPageSize
from PySide6.QtWidgets import QApplication

from pdfreader import printing as pr


def test_pages_to_print():
    assert pr.pages_to_print(5, pr.RANGE_ALL) == [0, 1, 2, 3, 4]
    assert pr.pages_to_print(5, pr.RANGE_CURRENT, current=3) == [3]
    assert pr.pages_to_print(5, pr.RANGE_SELECTION, selected=[4, 1, 9]) == [1, 4]
    assert pr.pages_to_print(5, pr.RANGE_SELECTION, current=2, selected=[]) == [2]
    assert pr.pages_to_print(5, pr.RANGE_PAGES, first=2, last=4) == [1, 2, 3]
    assert pr.pages_to_print(5, pr.RANGE_PAGES, first=4, last=99) == [3, 4]
    assert pr.pages_to_print(0, pr.RANGE_ALL) == []


def test_fit_on_paper():
    a4 = (595, 842)
    pl = pr.fit_on_paper(*a4, *a4)
    assert not pl.rotate and (round(pl.w), round(pl.h)) == a4 and pl.x == pl.y == 0
    # Querformat auf Hochformat-Papier: drehen und Fläche füllen
    pl = pr.fit_on_paper(842, 595, *a4)
    assert pl.rotate and round(pl.w) == 595 and round(pl.h) == 842
    pl = pr.fit_on_paper(842, 595, *a4, auto_rotate=False)
    assert not pl.rotate and round(pl.w) == 595 and pl.y > 0  # zentriert
    # Originalgröße: kleine Seite nicht vergrößern
    pl = pr.fit_on_paper(300, 300, *a4, shrink_only=True)
    assert (pl.w, pl.h) == (300, 300) and pl.x == (595 - 300) / 2


def test_render_for_print_rotates_and_caps_dpi():
    doc = fitz.open()
    page = doc.new_page(width=842, height=595)
    pix = pr.render_for_print(page, 595 * 2, 842 * 2, rotate=True)
    assert pix.height > pix.width  # gedreht
    pix = pr.render_for_print(page, 842 * 100, 595 * 100, rotate=False)
    assert pix.width <= 842 * pr.MAX_DPI / 72 + 1


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_print_pages_to_pdf(qapp, tmp_path):
    doc = fitz.open()
    for i in range(4):
        doc.new_page(width=595, height=842).insert_text((72, 72), f"Seite {i + 1}", fontsize=30)
    out = tmp_path / "druck.pdf"
    printer = pr.QPrinter(pr.QPrinter.PrinterMode.ScreenResolution)
    printer.setOutputFormat(pr.QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(out))
    printer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                      QMarginsF(10, 10, 10, 10)))
    assert pr.print_pages(printer, doc, [1, 3]) == 2
    printed = fitz.open(out)
    assert printed.page_count == 2
    # Inhalt ist als Bild drin: Seite ist nicht leer
    pix = printed[0].get_pixmap(dpi=30)
    assert len(set(pix.samples)) > 1


def test_preview_dialog_paints(qapp, tmp_path):
    doc = fitz.open()
    doc.new_page()
    dlg = pr.PreviewDialog(doc, "Test", [0])
    painted = []
    orig = pr.print_pages
    try:
        pr.print_pages = lambda *a, **k: painted.append(k.get("actual_size")) or 1
        dlg.actual_size.setChecked(True)
        dlg._paint(dlg.printer)
    finally:
        pr.print_pages = orig
    assert painted and painted[-1] is True
