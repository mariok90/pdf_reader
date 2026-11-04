"""Rauchtest der Oberfläche ohne Bildschirm (QT_QPA_PLATFORM=offscreen)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf as fitz
import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QMessageBox

from pdfreader import app as appmod
from tests.test_core import make_pdf, make_png


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(appmod.QSettings, "value",
                        lambda self, key, default=None, type=None: default)
    monkeypatch.setattr(appmod.QSettings, "setValue", lambda self, k, v: None)
    w = appmod.MainWindow()
    w.resize(1000, 800)
    w.show()
    yield w
    w.dirty = False
    w.close()


def pump(qapp, n=5):
    for _ in range(n):
        qapp.processEvents()


def test_open_sign_save(win, qapp, tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "vertrag.pdf", 3)
    assert win.open_path(str(pdf))
    pump(qapp)
    win.view._render_visible()
    assert win.doc.page_count == 3 and win.thumbs.count() == 3
    assert not win.view._pix_items[0].pixmap().isNull()

    sig = core_sig = make_png(tmp_path / "sig.png", 300, 60)
    monkeypatch.setattr(win, "_load_signature_bytes",
                        lambda: appmod.core.load_signature(sig, True))
    win.start_signature()
    assert win.view.signature is not None
    # Unterschrift auf Seite 1 an eine definierte Stelle schieben und vergrößern
    win.view.go_to_page(0)
    win.view._place_signature(0, fitz.Rect(300, 700, 500, 740))
    win.view.signature.set_display_width(250 * win.view.zoom)
    pump(qapp)
    if os.environ.get("SHOT"):
        win.grab().save(os.environ["SHOT"] + "_place.png")
    win.apply_signature()
    assert win.view.signature is None and win.dirty
    out = tmp_path / "signiert.pdf"
    win._save_to(out)
    doc = fitz.open(out)
    imgs = doc[0].get_images()
    assert len(imgs) == 1
    bbox = doc[0].get_image_rects(imgs[0][0])[0]
    assert abs(bbox.x0 - 300) < 1 and abs(bbox.y0 - 700) < 1 and abs(bbox.width - 250) < 1
    assert not win.dirty

    # Rückgängig entfernt die Unterschrift wieder
    win.undo()
    assert len(win.doc[0].get_images()) == 0


def test_delete_reorder_merge(win, qapp, tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "a.pdf", 4)
    win.open_path(str(pdf))
    pump(qapp)
    win.thumbs.item(1).setSelected(True)
    win.thumbs.item(2).setSelected(True)
    win.delete_selected()
    assert win.doc.page_count == 2 and win.thumbs.count() == 2
    assert [p.get_text().strip() for p in win.doc] == ["Seite 1", "Seite 4"]
    # Drag & Drop in der Seitenleiste simulieren
    item = win.thumbs.takeItem(1)
    win.thumbs.insertItem(0, item)
    win._apply_thumb_order()
    assert [p.get_text().strip() for p in win.doc] == ["Seite 4", "Seite 1"]
    win.undo()
    win.undo()
    assert win.doc.page_count == 4

    img = make_png(tmp_path / "bild.png", 500, 300)
    win._append([str(img)], fit_a4=True)
    assert win.doc.page_count == 5
    win.view.fit_page()
    win.view.zoom_in()
    pump(qapp)
    if os.environ.get("SHOT"):
        win.grab().save(os.environ["SHOT"] + "_view.png")


def test_dialogs(qapp, tmp_path):
    from pdfreader.dialogs import MergeDialog, PageRangeDialog
    a = make_pdf(tmp_path / "a.pdf", 1)
    img = make_png(tmp_path / "b.png")
    dlg = MergeDialog(None, initial_paths=[str(a), str(img), str(tmp_path / "x.docx")])
    assert dlg.paths() == [str(a), str(img)]  # nicht unterstütztes Format ignoriert
    dlg.list.item(1).setSelected(True)
    dlg._move(-1)
    assert dlg.paths() == [str(img), str(a)]
    rd = PageRangeDialog(None, "t", "l", 5, "2-3")
    rd._accept()
    assert rd.indices == [1, 2]
    rd.edit.setText("9")
    rd._accept()
    assert "außerhalb" in rd.error.text()


def test_open_image_becomes_unsaved_pdf(win, qapp, tmp_path):
    img = make_png(tmp_path / "foto.png", 400, 200)
    assert win.open_path(str(img))
    assert win.path is None and win.dirty and win.doc.page_count == 1
