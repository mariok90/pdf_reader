"""Rauchtest der Oberfläche ohne Bildschirm (QT_QPA_PLATFORM=offscreen)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pymupdf as fitz
import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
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
    monkeypatch.setattr(appmod, "signature_folder", lambda: tmp_path / "unterschriften")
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

    sig = make_png(tmp_path / "sig.png", 300, 60)
    win.sig_lib.add_from_file(sig, True)
    win._refresh_signatures()
    win.start_signature()
    assert win.view.tool == "signature" and win.view.overlays == []
    pump(qapp)
    # Vorschau folgt der Maus, ein Klick setzt die Unterschrift
    view = win.view
    view.go_to_page(0)
    tl = view.page_scene_rect(0).topLeft()
    vp = view.mapFromScene(tl.x() + 200 * view.zoom, tl.y() + 300 * view.zoom)
    QTest.mouseMove(view.viewport(), vp)
    assert view._ghost is not None and view._ghost.isVisible()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=vp)
    assert len(view.overlays) == 1 and view.tool == "signature"
    view.set_tool(None)
    assert view._ghost is None
    item = view.overlays[0]
    _, r = view._scene_rect_to_page(item.sceneBoundingRect())
    assert abs((r.x0 + r.x1) / 2 - 200) < 2 and abs((r.y0 + r.y1) / 2 - 300) < 2
    # Auch ein transparenter Punkt der Box (nicht die Linie selbst) trifft die Unterschrift
    from PIL import Image
    im = Image.new("RGBA", (200, 100), (255, 255, 255, 255))
    for x in range(0, 30):
        for y in range(0, 30):
            im.putpixel((x, y), (0, 0, 0, 255))
            im.putpixel((199 - x, 99 - y), (0, 0, 0, 255))
    im.save(tmp_path / "diag.png")
    view.scene().clearSelection()
    item.setSelected(True)
    view.replace_selected_signatures(appmod.core.load_signature(tmp_path / "diag.png", True))
    br = item.sceneBoundingRect()
    corner = view.mapFromScene(br.right() - 4, br.top() + 4)  # rechts oben: transparent
    view.scene().clearSelection()
    assert view.itemAt(corner) is item
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=corner)
    assert item.isSelected() and len(view.overlays) == 1
    # Danach verschieben und vergrößern
    view._place_overlay(item, 0, fitz.Point(300, 700))
    item.set_width_pt(250)
    pump(qapp)
    if os.environ.get("SHOT"):
        win.grab().save(os.environ["SHOT"] + "_place.png")
    out = tmp_path / "signiert.pdf"
    win._save_to(out)  # Speichern übernimmt die Unterschrift fest
    assert view.overlays == []
    doc = fitz.open(out)
    imgs = doc[0].get_images()
    assert len(imgs) == 1
    bbox = doc[0].get_image_rects(imgs[0][0])[0]
    assert abs(bbox.x0 - 300) < 1 and abs(bbox.y0 - 700) < 1 and abs(bbox.width - 250) < 1
    assert not win.dirty
    assert view.signature_width == pytest.approx(250, abs=1)  # Breite wird gemerkt

    # Rückgängig entfernt die Unterschrift wieder
    win.undo()
    assert len(win.doc[0].get_images()) == 0


def test_signature_field_and_zoom(win, qapp, tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "a.pdf", 1)
    win.open_path(str(pdf))
    pump(qapp)
    sig = make_png(tmp_path / "sig.png", 300, 60)
    win.sig_lib.add_from_file(sig, False)
    win._refresh_signatures()
    win._on_signature_field(0, fitz.Rect(100, 100, 300, 140))
    item = win.view.overlays[0]
    _, r = win.view._scene_rect_to_page(item.sceneBoundingRect())
    assert fitz.Rect(99, 99, 301, 141).contains(r) and abs(r.width - 200) < 1
    win.view.set_zoom(win.view.zoom * 2)
    pump(qapp)
    _, r2 = win.view._scene_rect_to_page(item.sceneBoundingRect())
    assert abs(r2.x0 - r.x0) < 0.5 and abs(r2.width - r.width) < 0.5
    win.view.set_tool("signature")
    win.view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert win.view.tool is None and len(win.view.overlays) == 1
    win.discard_fill()
    assert win.view.overlays == []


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


def test_fill_form_fields(win, qapp, tmp_path):
    from PySide6.QtTest import QTest
    from tests.test_core import make_form
    from pdfreader import core
    win.open_path(str(make_form(tmp_path / "form.pdf")))
    pump(qapp)
    view = win.view
    assert len(view.editable_field_indices()) == 6

    # Textfeld anklicken, tippen, Tab -> nächstes Feld öffnet sich
    view.activate_field(0)
    ed = view.editor_widget()
    assert ed is not None
    ed.setText("Max Müller")
    QTest.keyClick(ed, appmod.Qt.Key.Key_Tab)
    pump(qapp)
    assert core.form_fields(win.doc)[0].value == "Max Müller" and win.dirty
    assert view._editor_index == 1  # mehrzeiliges Feld ist jetzt offen
    view.editor_widget().setPlainText("Hallo\nWelt")
    view.close_editor(True)
    pump(qapp)

    # Kontrollkästchen und Optionsfeld per Klick umschalten
    view.activate_field(2)
    view.activate_field(4)
    # Auswahlliste
    view.activate_field(5)
    pump(qapp)
    combo = view.editor_widget()
    combo.setCurrentIndex(1)
    view.close_editor(True)
    pump(qapp)
    if os.environ.get("SHOT"):
        win.grab().save(os.environ["SHOT"] + "_form.png")
    vals = [f.value for f in core.form_fields(win.doc)]
    assert vals == ["Max Müller", "Hallo\nWelt", True, False, True, "Österreich"]

    out = tmp_path / "out.pdf"
    assert win._save_to(out)
    assert [f.value for f in core.form_fields(fitz.open(out))] == vals
    # Nach dem Speichern (Objekte neu nummeriert) geht das Ausfüllen weiter
    view.activate_field(2)
    assert core.form_fields(win.doc)[2].value is False
    win.undo()
    assert core.form_fields(win.doc)[2].value is True


def test_place_text_and_symbols(win, qapp, tmp_path):
    from PySide6.QtTest import QTest
    from pdfreader.viewer import TextBoxItem
    win.open_path(str(make_pdf(tmp_path / "a.pdf", 2)))
    pump(qapp)
    view = win.view
    win.toggle_tool("text")
    assert view.tool == "text" and win.fill_bar.isVisibleTo(win)
    item = view.add_overlay_at(0, fitz.Point(100, 300))
    assert isinstance(item, TextBoxItem) and item.is_editing()
    QTest.keyClicks(view.viewport(), "Erika Mustermann")
    pump(qapp)
    assert item.toPlainText() == "Erika Mustermann"
    # Entf während der Eingabe löscht ein Zeichen, nicht die Seite
    QTest.keyClick(view.viewport(), appmod.Qt.Key.Key_Delete)
    assert win.doc.page_count == 2
    item.clearFocus()
    pump(qapp)

    win.toggle_tool("check")
    view.add_overlay_at(0, fitz.Point(80, 400))
    win.toggle_tool("cross")
    x = view.add_overlay_at(0, fitz.Point(80, 450))
    win.toggle_tool("circle")
    view.add_overlay_at(1, fitz.Point(200, 200))
    assert len(view.overlays) == 4
    # Strg+Z entfernt zuerst das zuletzt gesetzte Element
    win.undo()
    assert len(view.overlays) == 3
    # Zoom ändern: Elemente bleiben an ihrer Stelle auf der Seite
    view.set_zoom(view.zoom * 1.5)
    pump(qapp)
    st = view._scene_rect_to_page(x.sceneBoundingRect())
    assert st[0] == 0 and abs(st[1].x0 - 74) < 0.5 and abs(st[1].y0 - 444) < 0.5
    # Markiertes Element mit Entf löschen (statt Seite)
    view.scene().clearSelection()
    x.setSelected(True)
    win.delete_selected()
    assert len(view.overlays) == 2 and win.doc.page_count == 2
    if os.environ.get("SHOT"):
        win.grab().save(os.environ["SHOT"] + "_fill.png")

    win.finish_fill()
    assert view.overlays == [] and view.tool is None and not win.fill_bar.isVisibleTo(win)
    text = win.doc[0].get_text()
    assert "Erika Mustermann" in text
    assert len(win.doc[0].get_drawings()) == 1  # der Haken
    out = tmp_path / "out.pdf"
    win._save_to(out)
    assert "Erika Mustermann" in fitz.open(out)[0].get_text()
    win.undo()
    assert "Erika Mustermann" not in win.doc[0].get_text()


def test_save_commits_pending_overlays(win, qapp, tmp_path):
    win.open_path(str(make_pdf(tmp_path / "a.pdf", 1)))
    pump(qapp)
    win.view.set_tool("dot")
    win.view.add_overlay_at(0, fitz.Point(50, 50))
    out = tmp_path / "out.pdf"
    win._save_to(out)
    assert len(fitz.open(out)[0].get_drawings()) == 1
    assert win.view.overlays == []


def test_signature_library_many_signatures(win, qapp, tmp_path, monkeypatch):
    """Mehrere gespeicherte Unterschriften, beliebig viele setzen, nichts wird überschrieben."""
    pdf = make_pdf(tmp_path / "a.pdf", 2)
    win.open_path(str(pdf))
    pump(qapp)
    view = win.view
    a = win.sig_lib.add_from_file(make_png(tmp_path / "a.png", 300, 60, color=(0, 0, 200, 255)), True, "Voll")
    b = win.sig_lib.add_from_file(make_png(tmp_path / "b.png", 100, 60, color=(200, 0, 0, 255)), True, "Kürzel")
    win._refresh_signatures()
    assert [win.sig_combo.itemText(i) for i in range(win.sig_combo.count())] == ["Voll", "Kürzel"]

    def click(page, x, y):
        tl = view.page_scene_rect(page).topLeft()
        vp = view.mapFromScene(tl.x() + x * view.zoom, tl.y() + y * view.zoom)
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=vp)

    win.use_signature(a.id)
    assert view.tool == "signature"
    view.go_to_page(0)
    pump(qapp)
    click(0, 150, 200)
    click(0, 150, 400)
    win.use_signature(b.id)  # andere Unterschrift wählen: bereits gesetzte bleiben, wie sie sind
    click(0, 400, 600)
    assert len(view.overlays) == 3
    datas = [it.image_bytes for it in view.overlays]
    assert datas[0] == datas[1] == a.path.read_bytes() and datas[2] == b.path.read_bytes()
    win.finish_fill()
    assert len({img[0] for img in win.doc[0].get_images()}) == 2  # A wird nur einmal gespeichert
    assert len(win.doc[0].get_image_info()) == 3

    # Zweite Runde: neue Unterschriften kommen dazu, die alten bleiben in der PDF
    win.use_signature(a.id)
    view.go_to_page(1)
    pump(qapp)
    click(1, 200, 300)
    win.finish_fill()
    assert len(win.doc[0].get_image_info()) == 3 and len(win.doc[1].get_image_info()) == 1

    # Werkzeug aus + gesetzte Unterschrift markiert: Auswahl tauscht gezielt nur diese aus
    win.use_signature(b.id)
    view.go_to_page(1)
    pump(qapp)
    click(1, 100, 100)
    view.set_tool(None)
    first = view.overlays[0]
    first.setSelected(False)
    view.overlays[-1].setSelected(True)
    win.use_signature(a.id)
    assert view.tool is None and view.overlays[-1].image_bytes == a.path.read_bytes()
    # Bibliothek bleibt gespeichert: neue Instanz liest dieselben Einträge
    again = appmod.core.SignatureLibrary(tmp_path / "unterschriften")
    assert [e.name for e in again.entries()] == ["Voll", "Kürzel"]


def test_draw_signature_canvas(qapp):
    from pdfreader.dialogs import SignatureCanvas
    c = SignatureCanvas()
    c.resize(400, 200)
    assert c.is_empty() and c.to_png() == b""
    QTest.mousePress(c, Qt.MouseButton.LeftButton, pos=c.rect().center() - QPointF(100, 0).toPoint())
    for dx in range(-100, 100, 10):
        QTest.mouseMove(c, c.rect().center() + QPointF(dx, (dx % 30) - 15).toPoint())
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, pos=c.rect().center() + QPointF(100, 0).toPoint())
    assert not c.is_empty()
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(c.to_png()))
    assert im.mode == "RGBA" and im.width > im.height
    assert im.getpixel((0, 0))[3] == 0  # Hintergrund transparent


def test_search_bar(win, qapp, tmp_path):
    pdf = make_pdf(tmp_path / "suche.pdf", 4)
    assert win.open_path(str(pdf))
    pump(qapp)
    assert win.search_bar.isHidden()
    win.a_find.trigger()
    pump(qapp)
    assert win.search_bar.isVisible() and win.search_bar.edit.hasFocus()

    QTest.keyClicks(win.search_bar.edit, "seite")
    QTest.keyClick(win.search_bar.edit, Qt.Key.Key_Return)  # löst die ausstehende Suche sofort aus
    pump(qapp)
    view = win.view
    assert [h.page for h in view.search_hits] == [0, 1, 2, 3]
    assert view.search_index == 0
    assert win.search_bar.count_label.text() == "1 von 4 Treffer"
    assert len(view._search_items) == 4

    QTest.keyClick(win.search_bar.edit, Qt.Key.Key_Return)
    QTest.keyClick(win.search_bar.edit, Qt.Key.Key_Return)
    pump(qapp)
    assert view.search_index == 2 and win.search_bar.count_label.text() == "3 von 4 Treffer"
    assert view.current_page() == 2  # zum Treffer gescrollt
    QTest.keyClick(win.search_bar.edit, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert view.search_index == 1
    win.a_find_prev.trigger()
    win.a_find_prev.trigger()
    assert view.search_index == 3  # läuft rundherum

    # Treffer überleben Zoom (Szene wird neu aufgebaut)
    view.set_zoom(view.zoom * 1.5)
    assert len(view._search_items) == 4 and all(it.scene() is view.scene() for it in view._search_items[0])

    # Seite löschen: Treffer werden neu bestimmt
    win._delete([0])
    pump(qapp)
    assert [h.page for h in view.search_hits] == [0, 1, 2]

    win.search_bar.edit.setText("gibt es nicht")
    win.search_bar.flush()
    assert view.search_hits == [] and win.search_bar.count_label.text() == "Keine Treffer"

    QTest.keyClick(win.search_bar.edit, Qt.Key.Key_Escape)
    pump(qapp)
    assert win.search_bar.isHidden() and view._search_items == []


def test_search_highlight_does_not_block_form_fields(win, qapp, tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 90), "Name", fontsize=12)
    w = fitz.Widget()
    w.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    w.field_name = "name"
    w.rect = fitz.Rect(60, 75, 300, 100)
    page.add_widget(w)
    path = tmp_path / "formular.pdf"
    doc.save(path)
    assert win.open_path(str(path))
    pump(qapp)
    win.show_search()
    win.search_bar.edit.setText("name")
    win.search_bar.flush()
    assert len(win.view.search_hits) == 1
    it = win.view._search_items[0][0]
    assert it.acceptedMouseButtons() == Qt.MouseButton.NoButton


def test_finder_file_open_event(qapp, tmp_path):
    """macOS schickt Dateien aus dem Finder als FileOpen-Ereignis statt als Argument."""
    from PySide6.QtGui import QFileOpenEvent

    class FakeWin:
        def __init__(self):
            self.opened = []

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def open_path(self, p):
            self.opened.append(p)

    class FakeApp:
        window = None
        pending: list = []

    fake = FakeApp()
    fake.pending = []
    pdf = str(tmp_path / "a.pdf")
    assert appmod.PdfApplication.event(fake, QFileOpenEvent(pdf)) is True
    assert fake.pending == [pdf]
    fake.window = FakeWin()
    assert appmod.PdfApplication.event(fake, QFileOpenEvent(pdf)) is True
    assert fake.window.opened == [pdf]


def test_field_editor_text_visible_in_dark_mode(win, qapp, tmp_path):
    """Im dunklen Design muss getippter Text im Feld dunkel auf Weiß erscheinen."""
    from PySide6.QtGui import QColor, QPalette
    from tests.test_core import make_form
    old = qapp.palette()
    dark = QPalette(old)
    for role, col in ((QPalette.ColorRole.Text, "#ffffff"), (QPalette.ColorRole.Base, "#202020"),
                      (QPalette.ColorRole.WindowText, "#ffffff"), (QPalette.ColorRole.Window, "#202020")):
        dark.setColor(role, QColor(col))
    qapp.setPalette(dark)
    try:
        win.open_path(str(make_form(tmp_path / "form.pdf")))
        pump(qapp)
        for index in (0, 1):  # einzeiliges und mehrzeiliges Textfeld
            win.view.activate_field(index)
            ed = win.view.editor_widget()
            if index == 0:
                ed.setText("WWWWWWWW")
                ed.deselect()
            else:
                ed.setPlainText("WWWWWWWW")
            pump(qapp)
            img = ed.grab().toImage()
            dark_pixels = sum(QColor(img.pixel(x, y)).lightness() < 100
                              for x in range(4, img.width() - 4) for y in range(4, img.height() - 4))
            win.view.close_editor(True)
            pump(qapp)
            # Der Textcursor allein sind nur wenige dunkle Pixel; acht „W“ sind deutlich mehr
            assert dark_pixels > 60, f"Feld {index}: getippter Text nicht sichtbar ({dark_pixels})"
    finally:
        qapp.setPalette(old)


def _drag(view, a, b):
    vp = view.viewport()
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, a)
    for t in (0.3, 0.6, 1.0):
        p = a + (b - a) * t
        QTest.mouseMove(vp, p)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b)


def _vp(view, page, x, y):
    tl = view.page_scene_rect(page).topLeft()
    return view.mapFromScene(tl.x() + x * view.zoom, tl.y() + y * view.zoom)


def test_select_and_copy_text(win, qapp, tmp_path):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 100), "Erste Zeile mit Text", fontname="helv", fontsize=14)
    p.insert_text((72, 130), "Zweite Zeile hier", fontname="helv", fontsize=14)
    doc.new_page().insert_text((72, 100), "Seite zwei", fontname="helv", fontsize=14)
    path = tmp_path / "text.pdf"
    doc.save(path)
    assert win.open_path(str(path))
    pump(qapp)
    view = win.view
    view.set_zoom(1.0)
    view.go_to_page(0)
    pump(qapp)
    QApplication.clipboard().clear()

    _drag(view, _vp(view, 0, 70, 95), _vp(view, 0, 400, 126))
    pump(qapp)
    assert view.selected_text() == "Erste Zeile mit Text\nZweite Zeile hier"
    assert len(view._sel_items) == 2
    win.a_copy.trigger()
    assert QApplication.clipboard().text() == "Erste Zeile mit Text\nZweite Zeile hier"

    # Doppelklick markiert ein Wort
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      _vp(view, 0, 80, 126))
    assert view.selected_text() == "Zweite"

    # einfacher Klick hebt die Markierung auf
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(view, 0, 300, 400))
    assert not view.has_selection() and view._sel_items == []

    # Alles auswählen über alle Seiten; Markierung überlebt Zoom
    win.a_select_all.trigger()
    assert view.selected_text() == "Erste Zeile mit Text\nZweite Zeile hier\nSeite zwei"
    view.set_zoom(1.5)
    assert len(view._sel_items) == 3
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert not view.has_selection()


def test_selection_does_not_steal_clicks_from_fields_and_tools(win, qapp, tmp_path):
    from tests.test_core import make_form
    assert win.open_path(str(make_form(tmp_path / "form.pdf")))
    pump(qapp)
    view = win.view
    f = view.fields[0]
    view.go_to_page(f.page)
    pump(qapp)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(view, f.page, f.rect.x0 + 5, f.rect.y0 + 5))
    pump(qapp)
    assert view.editor_widget() is not None and not view.has_selection()
    view.close_editor(False)
    # mit aktivem Werkzeug setzt ein Klick ein Element statt zu markieren
    win.toggle_tool("check")
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(view, f.page, 300, 600))
    assert len(view.overlays) == 1 and not view.has_selection()


def test_selection_cleared_after_edit(win, qapp, tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", 2)
    assert win.open_path(str(pdf))
    pump(qapp)
    win.view.select_all()
    assert win.view.has_selection()
    win._delete([0])
    assert not win.view.has_selection()
def test_ribbon_and_theme(win, qapp):
    from pdfreader import theme
    # Reiter statt Werkzeugleiste; alle wichtigen Aktionen sind über die Reiter erreichbar
    tabs = [win.ribbon.tabs.tabText(i).replace("&&", "&") for i in range(win.ribbon.tabs.count())]
    assert tabs == ["Datei", "Start", "Seiten", "Ausfüllen & Unterschreiben", "Kommentieren", "Ansicht"]
    on_ribbon = {b.defaultAction() for b in win.ribbon.all_buttons()}
    for a in (win.a_open, win.a_save, win.a_copy, win.a_select_all, win.a_merge, win.a_extract, win.a_split, win.a_sign,
              win.a_fill_done, win.a_zoom_in, win.a_theme, *win.tool_actions.values(),
              *win.comment_actions.values(), win.a_comment_color, win.a_comment_list, win.a_comment_delete):
        assert a in on_ribbon and not a.icon().isNull()
    # Tastenkürzel funktionieren auch bei ausgeblendeter Menüleiste
    assert win.a_open in win.actions()

    win.set_theme_mode("dark")
    assert win.theme is theme.DARK and qapp.palette().window().color().name() == theme.DARK.window
    assert win.view.backgroundBrush().color().name() == theme.DARK.canvas
    win.set_theme_mode("light")
    assert win.theme is theme.LIGHT and qapp.palette().text().color().name() == theme.LIGHT.text
    win.set_theme_mode("system")
    assert win.theme in (theme.LIGHT, theme.DARK) and win.theme_actions["system"].isChecked()


def test_print_commits_overlays_and_passes_pages(win, qapp, tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "druck.pdf", 3)
    assert win.open_path(str(pdf))
    pump(qapp)
    calls = []
    monkeypatch.setattr(appmod.printing, "print_dialog",
                        lambda parent, doc, title, current, selected: calls.append(
                            (doc.page_count, title, current, selected, len(win.view.overlays))) or 3)
    win.view.add_overlay_at(0, fitz.Point(100, 100), "check")
    assert len(win.view.overlays) == 1
    win.thumbs.item(2).setSelected(True)
    win.a_print.trigger()
    assert calls == [(3, "druck.pdf", 0, [2], 0)]  # Haken vorher fest übernommen
    assert "3 Seiten" in win.statusBar().currentMessage()
    assert win.a_print.shortcut().matches(appmod.QKeySequence("Ctrl+P")) == appmod.QKeySequence.SequenceMatch.ExactMatch

    shown = []
    monkeypatch.setattr(appmod.printing.PreviewDialog, "exec", lambda self: shown.append(self.pages) or 0)
    win.a_print_preview.trigger()
    assert shown == [[0, 1, 2]]


def _text_pdf(tmp_path, rotation=0):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 100), "Erste Zeile mit Text", fontname="helv", fontsize=14)
    p.insert_text((72, 130), "Zweite Zeile hier", fontname="helv", fontsize=14)
    p.set_rotation(rotation)
    path = tmp_path / "kommentar.pdf"
    doc.save(path)
    return path


def test_highlight_underline_strikeout(win, qapp, tmp_path, monkeypatch):
    from pdfreader import core
    asked = []
    monkeypatch.setattr(win, "_ask_note_text", lambda title, text="": asked.append(title))
    assert win.open_path(str(_text_pdf(tmp_path)))
    pump(qapp)
    view = win.view
    view.set_zoom(1.0)
    view.go_to_page(0)
    pump(qapp)

    # Werkzeug an, Text überstreichen: beim Loslassen wird hervorgehoben, das Werkzeug bleibt an
    win.comment_actions["highlight"].trigger()
    assert view.tool == "highlight" and win.comment_actions["highlight"].isChecked()
    assert not win.fill_bar.isVisible()
    _drag(view, _vp(view, 0, 70, 95), _vp(view, 0, 400, 126))
    pump(qapp)
    cs = core.comments(win.doc)
    assert [c.kind for c in cs] == ["highlight"]
    assert cs[0].marked_text == "Erste Zeile mit Text Zweite Zeile hier" and len(cs[0].rects) == 2
    assert cs[0].color == pytest.approx((1.0, 0xd4 / 255, 0.0), abs=0.01)
    assert view.tool == "highlight" and win.dirty and not view.has_selection()

    # erst markieren, dann Unterstreichen klicken: sofort angewendet, Werkzeug bleibt aus
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.tool is None
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      _vp(view, 0, 80, 126))
    assert asked == ["Notiz hinzufügen"]  # Doppelklick auf die Hervorhebung öffnet ihre Notiz
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(view, 0, 300, 400))
    view.select_word_at(view.mapToScene(_vp(view, 0, 80, 126)))
    assert view.selected_text() == "Zweite"
    win.comment_actions["underline"].trigger()
    assert view.tool is None and not win.comment_actions["underline"].isChecked()
    win.toggle_comment_tool("strikeout")
    _drag(view, _vp(view, 0, 70, 95), _vp(view, 0, 110, 105))
    kinds = [c.kind for c in core.comments(win.doc)]
    assert kinds == ["highlight", "underline", "strikeout"]
    assert core.comments(win.doc)[1].marked_text == "Zweite"

    # Rückgängig nimmt einen Schritt zurück
    win.undo()
    assert [c.kind for c in core.comments(win.doc)] == ["highlight", "underline"]

    # Speichern: Kommentare bleiben echte PDF-Anmerkungen
    out = tmp_path / "gespeichert.pdf"
    win.path = out
    assert win.save()
    assert [a.type[1] for a in fitz.open(out)[0].annots()] == ["Highlight", "Underline"]


def test_note_edit_color_delete(win, qapp, tmp_path, monkeypatch):
    from pdfreader import core
    assert win.open_path(str(_text_pdf(tmp_path, rotation=90)))
    pump(qapp)
    view = win.view
    view.set_zoom(1.0)
    view.go_to_page(0)
    pump(qapp)
    answers = ["Bitte prüfen – äöü"]
    monkeypatch.setattr(win, "_ask_note_text", lambda title, text="": answers.pop(0) if answers else None)

    win.comment_actions["note"].trigger()
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(view, 0, 300, 300))
    pump(qapp)
    cs = core.comments(win.doc)
    assert len(cs) == 1 and cs[0].kind == "note" and cs[0].content == "Bitte prüfen – äöü"
    assert cs[0].rect.contains(fitz.Point(300, 300))  # sitzt da, wo geklickt wurde (gedrehte Seite)
    assert view.tool is None and view.selected_comment.xref == cs[0].xref

    # Abbrechen beim Bearbeiten ändert nichts
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      _vp(view, 0, 300, 300))
    assert core.comments(win.doc)[0].content == "Bitte prüfen – äöü"
    answers.append("Neu")
    view.commentAction.emit("edit", view.selected_comment, None)
    assert core.comments(win.doc)[0].content == "Neu"

    # Farbe über das Farbmenü (gilt für den ausgewählten Kommentar)
    win._fill_comment_color_menu()
    win._set_comment_color("#1a73e8")
    assert core.comments(win.doc)[0].color == pytest.approx((0x1a / 255, 0x73 / 255, 0xe8 / 255), abs=0.01)

    # Rechtsklick-Menü bietet Bearbeiten, Farbe, Löschen
    menu = view.comment_menu(view.selected_comment)
    assert [a.text() for a in menu.actions() if a.text()] == ["Notiz bearbeiten …", "Farbe", "Kommentar löschen"]

    # Kommentarliste
    win.a_comment_list.trigger()
    assert win.comment_panel.isVisible() and win.comment_list.count() == 1
    assert "Seite 1 · Notiz" in win.comment_list.item(0).text() and "Neu" in win.comment_list.item(0).text()

    # Anklicken + Entf löscht nur den Kommentar, nicht die Seite
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _vp(view, 0, 300, 300))
    assert view.selected_comment is not None and win.a_comment_delete.isEnabled()
    win.a_delete.trigger()
    assert core.comments(win.doc) == [] and win.doc.page_count == 1
    assert view.selected_comment is None and win.comment_list.count() == 0
    win.undo()
    assert len(core.comments(win.doc)) == 1 and win.comment_list.count() == 1


def test_freehand_ink(win, qapp, tmp_path):
    from pdfreader import core
    assert win.open_path(str(make_pdf(tmp_path / "a.pdf", 2)))
    pump(qapp)
    view = win.view
    view.set_zoom(1.0)
    view.go_to_page(1)
    pump(qapp)
    win._set_ink_width(4.0)
    assert view.tool == "ink"
    win._color_tool = "ink"
    win._set_comment_color("#e02424")
    _drag(view, _vp(view, 1, 100, 300), _vp(view, 1, 250, 380))
    _drag(view, _vp(view, 1, 100, 400), _vp(view, 1, 250, 480))
    pump(qapp)
    cs = core.comments(win.doc)
    assert [c.kind for c in cs] == ["ink", "ink"] and all(c.page == 1 for c in cs)
    assert cs[0].rect.contains(fitz.Point(175, 340)) and cs[0].color == pytest.approx((0xe0 / 255, 0x24 / 255, 0x24 / 255), abs=0.01)
    page = win.doc[1]
    assert next(page.annots()).border["width"] == pytest.approx(4.0)
    assert view.tool == "ink" and view._ink is None
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert view.tool is None and win.statusBar().currentMessage() == ""
