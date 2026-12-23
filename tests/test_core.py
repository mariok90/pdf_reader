import io
from pathlib import Path

import pymupdf as fitz
import pytest
from PIL import Image

from pdfreader import core


def make_pdf(path, n, size=(595, 842)):
    doc = fitz.open()
    for i in range(n):
        p = doc.new_page(width=size[0], height=size[1])
        p.insert_text((72, 72), f"Seite {i + 1}", fontsize=20)
    doc.save(path)
    return path


def make_png(path, w=200, h=80, color=(0, 0, 200, 255), bg=(255, 255, 255, 255)):
    im = Image.new("RGBA", (w, h), bg)
    for x in range(20, w - 20):
        for y in range(h // 2 - 3, h // 2 + 3):
            im.putpixel((x, y), color)
    im.save(path)
    return path


def page_texts(doc):
    return [doc[i].get_text().strip() for i in range(doc.page_count)]


def test_parse_ranges():
    assert core.parse_page_ranges("1-3, 5", 10) == [0, 1, 2, 4]
    assert core.parse_page_ranges("8-", 10) == [7, 8, 9]
    assert core.parse_page_ranges("-2", 10) == [0, 1]
    assert core.parse_page_ranges("3;1", 10) == [2, 0]
    for bad in ["", "0", "11", "a", "5-3", "-"]:
        with pytest.raises(ValueError):
            core.parse_page_ranges(bad, 10)
    assert core.format_page_ranges([0, 1, 2, 4]) == "1-3, 5"


def test_merge_pdfs_and_images(tmp_path):
    a = make_pdf(tmp_path / "a.pdf", 2)
    b = make_pdf(tmp_path / "b.pdf", 3)
    img = make_png(tmp_path / "foto.png", 400, 300)
    jpg = tmp_path / "foto.jpg"
    Image.new("RGB", (300, 600), (10, 200, 10)).save(jpg)
    doc = core.merge_files([a, img, b, jpg], fit_images_a4=True)
    assert doc.page_count == 7
    # Querformat-Bild -> A4 quer, Hochformat-Bild -> A4 hoch
    assert doc[2].rect.width > doc[2].rect.height
    assert round(doc[6].rect.width) == 595
    assert page_texts(doc)[3] == "Seite 1"
    out = tmp_path / "merged.pdf"
    core.save_pdf(doc, out)
    assert fitz.open(out).page_count == 7


def test_image_native_size(tmp_path):
    img = make_png(tmp_path / "x.png", 960, 480)
    doc = core.image_to_pdf(img, fit_a4=False)
    assert round(doc[0].rect.width) == 720 and round(doc[0].rect.height) == 360


def test_delete_extract_split_rotate_reorder(tmp_path):
    doc = core.open_pdf(make_pdf(tmp_path / "a.pdf", 5))
    core.delete_pages(doc, [1, 3])
    assert page_texts(doc) == ["Seite 1", "Seite 3", "Seite 5"]
    with pytest.raises(ValueError):
        core.delete_pages(doc, [0, 1, 2])
    ex = core.extract_pages(doc, [2, 0])
    assert page_texts(ex) == ["Seite 5", "Seite 1"]
    files = core.split_into_single_pages(doc, tmp_path / "split", "a")
    assert [f.name for f in files] == ["a_Seite_01.pdf", "a_Seite_02.pdf", "a_Seite_03.pdf"]
    core.rotate_pages(doc, [0], 90)
    core.rotate_pages(doc, [0], 90)
    assert doc[0].rotation == 180
    core.reorder_pages(doc, [2, 1, 0])
    assert page_texts(doc) == ["Seite 5", "Seite 3", "Seite 1"]


def test_save_over_opened_file(tmp_path):
    p = make_pdf(tmp_path / "a.pdf", 3)
    doc = core.open_pdf(p)
    core.delete_pages(doc, [0])
    core.save_pdf(doc, p)  # gleiche Datei überschreiben
    assert fitz.open(p).page_count == 2


def test_white_background_removed(tmp_path):
    png = make_png(tmp_path / "sig.png")
    data = core.load_signature(png, remove_white=True)
    im = Image.open(io.BytesIO(data))
    assert im.mode == "RGBA"
    assert im.size[1] < 80  # weißer Rand abgeschnitten
    assert im.getpixel((0, 0))[3] == 255  # Strich bleibt
    assert im.getpixel((im.size[0] // 2, 0))[3] == 255
    full = Image.open(png).convert("RGBA")
    assert full.getpixel((0, 0))[3] == 255  # Original unverändert


def _blue_pixels_center(doc, page_index):
    pix = doc[page_index].get_pixmap(alpha=False)
    xs, ys = [], []
    for y in range(0, pix.height, 2):
        for x in range(0, pix.width, 2):
            r, g, b = pix.pixel(x, y)
            if b > 150 and r < 80 and g < 80:
                xs.append(x)
                ys.append(y)
    assert xs, "Unterschrift nicht gefunden"
    return (min(xs), min(ys), max(xs), max(ys))


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_stamp_lands_where_placed(tmp_path, rotation):
    doc = core.open_pdf(make_pdf(tmp_path / "a.pdf", 1))
    doc[0].set_rotation(rotation)
    sig = core.load_signature(make_png(tmp_path / "sig.png", 200, 40), remove_white=True)
    target = fitz.Rect(100, 300, 300, 340)  # in angezeigten Koordinaten
    core.stamp_image(doc, 0, target, sig)
    x0, y0, x1, y1 = _blue_pixels_center(doc, 0)
    # Strich muss im Zielrechteck liegen und waagerecht (breit, flach) erscheinen
    assert target.x0 - 2 <= x0 and x1 <= target.x1 + 2, (rotation, x0, x1)
    assert target.y0 - 2 <= y0 and y1 <= target.y1 + 2, (rotation, y0, y1)
    assert (x1 - x0) > 3 * (y1 - y0)


def test_snapshot_restore(tmp_path):
    doc = core.open_pdf(make_pdf(tmp_path / "a.pdf", 3))
    snap = core.snapshot(doc)
    core.delete_pages(doc, [0])
    doc2 = core.restore(snap)
    assert doc2.page_count == 3


def test_password(tmp_path):
    doc = fitz.open()
    doc.new_page()
    p = tmp_path / "secret.pdf"
    doc.save(p, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="geheim", owner_pw="geheim")
    with pytest.raises(core.PasswordRequired):
        core.open_pdf(p)
    with pytest.raises(core.PasswordRequired):
        core.open_pdf(p, "falsch")
    assert core.open_pdf(p, "geheim").page_count == 1


# PyMuPDF 1.x ist die einzige fertig gebaute Version für Intel-Macs. Es legt Optionsfelder nicht als
# gemeinsame Gruppe an (und scheitert an eingeschalteten), deshalb wird die Gruppe dort von Hand gebaut.
OLD_PYMUPDF = int(fitz.VersionBind.split(".")[0]) < 2


def _group_radios(doc, xrefs, name, states, selected):
    """Fasst einzelne Optionsfelder zu einer Gruppe „name“ zusammen, wie sie echte Formulare haben."""
    parent = doc.get_new_xref()
    kids = " ".join(f"{x} 0 R" for x in xrefs)
    doc.update_object(parent, f"<< /FT /Btn /Ff 49152 /T ({name}) /Kids [{kids}] /V /{selected} >>")
    for x, state in zip(xrefs, states):
        ap = doc.xref_get_key(x, "AP/N")[1].replace("/Yes", f"/{state}")
        doc.xref_set_key(x, "AP/N", ap)
        doc.xref_set_key(x, "AS", f"/{state}" if state == selected else "/Off")
        for key in ("T", "FT", "Ff", "V"):
            doc.xref_set_key(x, key, "null")
        doc.xref_set_key(x, "Parent", f"{parent} 0 R")
    cat = doc.pdf_catalog()
    kind, fields = doc.xref_get_key(cat, "AcroForm/Fields")
    for x in xrefs:
        fields = fields.replace(f"{x} 0 R", "")
    doc.xref_set_key(cat, "AcroForm/Fields", fields[:-1] + f" {parent} 0 R]")


def make_form(path):
    """PDF mit Textfeld, mehrzeiligem Feld, Kontrollkästchen, Optionsgruppe und Auswahlliste."""
    doc = fitz.open()
    page = doc.new_page()

    def add(t, name, rect, **kw):
        w = fitz.Widget()
        w.field_type, w.field_name, w.rect = t, name, fitz.Rect(rect)
        for k, v in kw.items():
            setattr(w, k, v)
        page.add_widget(w)

    add(fitz.PDF_WIDGET_TYPE_TEXT, "Name", (100, 100, 300, 120))
    add(fitz.PDF_WIDGET_TYPE_TEXT, "Bemerkung", (100, 140, 300, 200), field_flags=1 << 12)
    add(fitz.PDF_WIDGET_TYPE_CHECKBOX, "Einverstanden", (100, 220, 114, 234))
    if not OLD_PYMUPDF:
        add(fitz.PDF_WIDGET_TYPE_RADIOBUTTON, "Anrede", (100, 250, 114, 264), field_value=True)
        add(fitz.PDF_WIDGET_TYPE_RADIOBUTTON, "Anrede", (150, 250, 164, 264), field_value=False)
    else:
        add(fitz.PDF_WIDGET_TYPE_RADIOBUTTON, "Anrede", (100, 250, 114, 264), field_value=False)
        add(fitz.PDF_WIDGET_TYPE_RADIOBUTTON, "Anrede", (150, 250, 164, 264), field_value=False)
        radios = [w.xref for w in page.widgets(types=[fitz.PDF_WIDGET_TYPE_RADIOBUTTON])]
        _group_radios(doc, radios, "Anrede", ["Herr", "Frau"], "Herr")
    add(fitz.PDF_WIDGET_TYPE_COMBOBOX, "Land", (100, 280, 250, 300), choice_values=["Deutschland", "Österreich"])
    doc.save(path)
    return path


def test_form_fields_fill_and_save(tmp_path):
    doc = core.open_pdf(make_form(tmp_path / "form.pdf"))
    fields = core.form_fields(doc)
    assert [f.kind for f in fields] == ["text", "text", "checkbox", "radio", "radio", "combo"]
    name, note, check, r1, r2, land = fields
    assert note.multiline and not name.multiline
    assert land.options == ["Deutschland", "Österreich"]
    assert r1.value is True and r2.value is False and check.value is False

    core.set_field_value(doc, 0, name.xref, "Jürgen Weiß")
    core.set_field_value(doc, 0, note.xref, "Zeile 1\nZeile 2")
    core.set_field_value(doc, 0, check.xref, True)
    core.set_field_value(doc, 0, r2.xref, True)
    core.set_field_value(doc, 0, land.xref, "Österreich")
    out = tmp_path / "ausgefuellt.pdf"
    core.save_pdf(doc, out)

    # Beim Speichern werden Objekte neu nummeriert, daher über die Reihenfolge vergleichen
    values = [f.value for f in core.form_fields(core.open_pdf(out))]
    assert values == ["Jürgen Weiß", "Zeile 1\nZeile 2", True, False, True, "Österreich"]
    assert "Jürgen Weiß" in core.open_pdf(out)[0].get_text()

    # Speichern nummeriert auch im offenen Dokument neu -> Felder neu lesen
    check = core.form_fields(doc)[2]
    core.set_field_value(doc, 0, check.xref, False)
    assert core.form_fields(doc)[2].value is False


def test_no_form_fields(tmp_path):
    assert core.form_fields(core.open_pdf(make_pdf(tmp_path / "a.pdf", 1))) == []


@pytest.mark.parametrize("rotation", [0, 90])
def test_insert_text_box(tmp_path, rotation):
    doc = core.open_pdf(make_pdf(tmp_path / "a.pdf", 1))
    doc[0].set_rotation(rotation)
    core.insert_text_box(doc, 0, (100, 200), "Grüße aus Köln – 5 €\nzweite Zeile", fontsize=12,
                         color=(0, 0, 1))
    out = tmp_path / "t.pdf"
    core.save_pdf(doc, out)
    page = core.open_pdf(out)[0]
    text = page.get_text()
    assert "Grüße aus Köln – 5 €" in text and "zweite Zeile" in text
    # Position in Anzeige-Koordinaten prüfen
    spans = [s for b in page.get_text("dict")["blocks"] for ln in b.get("lines", []) for s in ln["spans"]
             if s["text"].startswith("Grüße")]
    box = fitz.Rect(spans[0]["bbox"]) * page.rotation_matrix
    box.normalize()
    assert abs(box.x0 - 100) < 2 and 195 < box.y0 < 205
    core.insert_text_box(doc, 0, (0, 0), "   ")  # leerer Text macht nichts


def _ink_bbox(page, dpi_scale=2):
    """Bereich mit dunklen Pixeln (in Anzeige-Koordinaten der Seite)."""
    pix = page.get_pixmap(matrix=fitz.Matrix(dpi_scale, dpi_scale), alpha=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    bbox = im.point(lambda v: 255 if v < 128 else 0).getbbox()
    return fitz.Rect(bbox) / dpi_scale


@pytest.mark.parametrize("kind", list(core.SYMBOLS))
@pytest.mark.parametrize("rotation", [0, 90])
def test_draw_symbol(kind, rotation):
    doc = fitz.open()
    page = doc.new_page()
    page.set_rotation(rotation)
    rect = fitz.Rect(200, 300, 220, 320)
    core.draw_symbol(doc, 0, kind, rect)
    ink = _ink_bbox(doc[0])
    assert ink in rect + (-3, -3, 3, 3), (kind, ink)
    assert ink.width > 8 and ink.height > 8
    with pytest.raises(ValueError):
        core.symbol_strokes("stern", rect)


def test_signature_library(tmp_path):
    lib = core.SignatureLibrary(tmp_path / "sig")
    assert lib.entries() == []
    a = lib.add_from_file(make_png(tmp_path / "a.png"), True)
    b = lib.add(make_png(tmp_path / "b.png").read_bytes(), "Kürzel")
    assert [e.name for e in lib.entries()] == ["Unterschrift 1", "Kürzel"]
    assert Image.open(io.BytesIO(lib.data(a.id))).mode == "RGBA"
    lib.rename(a.id, "Voll")
    lib.move(b.id, -1)
    assert [e.name for e in core.SignatureLibrary(tmp_path / "sig").entries()] == ["Kürzel", "Voll"]
    lib.remove(b.id)
    assert [e.id for e in lib.entries()] == [a.id] and not b.path.exists()
    with pytest.raises(Exception):
        lib.add(b"kein bild")
    assert len(lib.entries()) == 1


# ---------------------------------------------------------------------------- Textsuche
def _text_doc():
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 100), "Größe und ÄRGER über Straße", fontname="helv", fontsize=12)
    p.insert_text((72, 130), "ärger am Zeilenende", fontname="helv", fontsize=12)
    p2 = doc.new_page()
    p2.insert_text((72, 100), "Noch einmal Ärger", fontname="helv", fontsize=12)
    return doc


def test_search_ignores_case_including_umlauts():
    doc = _text_doc()
    hits = core.search_text(doc, "ÄrGeR")
    assert [h.page for h in hits] == [0, 0, 1]
    assert all(len(h.rects) == 1 for h in hits)
    assert core.search_text(doc, "straße")[0].page == 0
    assert core.search_text(doc, "gibt es nicht") == []
    assert core.search_text(doc, "   ") == []


def test_search_hit_rect_covers_word():
    doc = _text_doc()
    (hit,) = core.search_text(doc, "größe")
    words = {w[4]: fitz.Rect(w[:4]) for w in doc[0].get_text("words")}
    r = hit.rects[0]
    assert abs(r.x0 - words["Größe"].x0) < 1 and abs(r.x1 - words["Größe"].x1) < 1


def test_search_across_line_break_gives_rect_per_line():
    doc = _text_doc()
    (hit,) = core.search_text(doc, "über  Straße\nÄRGER am")
    assert hit.page == 0 and len(hit.rects) == 2
    assert hit.rects[0].y1 < hit.rects[1].y1


def test_search_rects_follow_page_rotation():
    doc = _text_doc()
    before = core.search_text(doc, "Größe")[0].rects[0]
    doc[0].set_rotation(90)
    after = core.search_text(doc, "Größe")[0].rects[0]
    assert doc[0].rect.contains(after)
    assert abs(after.width - before.height) < 1 and abs(after.height - before.width) < 1


def test_search_uses_cache():
    doc = _text_doc()
    cache = {}
    assert len(core.search_text(doc, "ärger", cache)) == 3
    assert set(cache) == {0, 1}
    cache[1] = core.PageText("", "", [], [])  # Cache wird wirklich benutzt
    assert len(core.search_text(doc, "ärger", cache)) == 2


# ---------------------------------------------------------------------------- Text markieren
def _two_lines():
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((72, 100), "Hallo Welt, das ist Zeile eins.", fontname="helv", fontsize=12)
    p.insert_text((72, 120), "Und hier Zeile zwei.", fontname="helv", fontsize=12)
    return doc, core.page_text(p)


def test_char_at_and_text_range_keep_line_breaks():
    _doc, pt = _two_lines()
    a = core.char_at(pt, (72, 96))
    b = core.char_at(pt, (500, 116))  # rechts neben Zeile zwei: bis zum Zeilenende
    assert a == 0
    assert core.text_range(pt, a, b) == "Hallo Welt, das ist Zeile eins.\nUnd hier Zeile zwei."
    assert core.char_at(pt, (500, 500), snap=False) is None
    assert core.char_at(pt, (73, 96), snap=False) == 0


def test_word_bounds():
    _doc, pt = _two_lines()
    i = pt.text.index("Welt")
    a, b = core.word_bounds(pt, i + 2)
    assert pt.text[a:b] == "Welt"
    i = pt.text.index("eins")
    a, b = core.word_bounds(pt, i)
    assert pt.text[a:b] == "eins"  # Punkt am Satzende nicht mit markieren


def test_line_rects_one_per_line():
    _doc, pt = _two_lines()
    rects = core.line_rects(pt, pt.text.index("eins"), pt.text.index("hier") + 4)
    assert len(rects) == 2 and rects[0].y1 < rects[1].y1


# ---------------------------------------------------------------- Vorhandenen Text ändern
def make_text_doc(rotation=0):
    doc = fitz.open()
    p = doc.new_page()
    p.draw_rect(fitz.Rect(60, 85, 400, 125), fill=(1, 1, 0.6), color=None)  # farbiger Hintergrund
    p.insert_text((72, 100), "Rechnung Nr. 12345", fontname="helv", fontsize=12)
    p.insert_text((72, 118), "Betrag: 99,00 Euro", fontname="tibo", fontsize=14, color=(0.8, 0, 0))
    p.insert_text((72, 140), "Nächste Zeile bleibt", fontname="helv", fontsize=11)
    p.insert_text((300, 400), "Senkrecht", fontname="cour", fontsize=10, rotate=90)
    p.set_rotation(rotation)
    return fitz.open("pdf", doc.tobytes())


@pytest.mark.parametrize("rotation", [0, 90])
def test_text_lines_style(rotation):
    doc = make_text_doc(rotation)
    lines = {ln.text: ln for ln in core.text_lines(doc[0])}
    assert set(lines) == {"Rechnung Nr. 12345", "Betrag: 99,00 Euro", "Nächste Zeile bleibt", "Senkrecht"}
    b = lines["Betrag: 99,00 Euro"]
    assert b.size == pytest.approx(14) and b.bold and b.serif and not b.mono
    assert b.color == pytest.approx((0.8, 0, 0), abs=0.01)
    assert core.fallback_font_code(b) == "tibo"
    assert core.fallback_font_code(lines["Senkrecht"]) == "cour"
    assert core.fallback_font_code(lines["Rechnung Nr. 12345"]) == "helv"
    # Treffer per Punkt in Anzeige-Koordinaten
    r = lines["Rechnung Nr. 12345"].rect
    assert core.text_line_at(list(lines.values()), r.tl + (r.br - r.tl) * 0.5).text == "Rechnung Nr. 12345"
    assert core.text_line_at(list(lines.values()), (5, 5)) is None


@pytest.mark.parametrize("rotation", [0, 90])
def test_replace_text_line(rotation):
    doc = make_text_doc(rotation)
    page = doc[0]
    lines = {ln.text: ln for ln in core.text_lines(page)}
    bg_before = page.get_pixmap(clip=fitz.Rect(350, 90, 395, 120) * page.rotation_matrix).pixel(5, 5)
    assert core.replace_text_line(doc, lines["Betrag: 99,00 Euro"], "Betrag: 120,00 € (geändert)") == "tibo"
    core.replace_text_line(doc, lines["Senkrecht"], "Senkrecht neu")
    new = {ln.text: ln for ln in core.text_lines(doc[0])}
    assert "Betrag: 99,00 Euro" not in new and "Senkrecht" not in new
    assert {"Rechnung Nr. 12345", "Nächste Zeile bleibt", "Senkrecht neu"} <= set(new)
    changed = new["Betrag: 120,00 € (geändert)"]
    old = lines["Betrag: 99,00 Euro"]
    assert changed.size == pytest.approx(14) and changed.bold and changed.serif
    assert changed.color == pytest.approx((0.8, 0, 0), abs=0.01)
    assert changed.origin.y == pytest.approx(old.origin.y, abs=0.1)
    assert changed.origin.x == pytest.approx(old.origin.x, abs=0.1)
    assert new["Senkrecht neu"].direction == (0, -1)
    # Hintergrund (Grafik) bleibt erhalten
    page = doc[0]
    assert page.get_pixmap(clip=fitz.Rect(350, 90, 395, 120) * page.rotation_matrix).pixel(5, 5) == bg_before
    assert bg_before != (255, 255, 255)


def test_replace_text_line_empty_removes():
    doc = make_text_doc()
    line = next(ln for ln in core.text_lines(doc[0]) if ln.text.startswith("Rechnung"))
    assert core.replace_text_line(doc, line, "  ") == "none"
    assert not any(ln.text.startswith("Rechnung") for ln in core.text_lines(doc[0]))


def test_font_key():
    assert core.font_key("ABCDEF+Arial-BoldMT") == ("arial", True, False)
    assert core.font_key("Arial,Bold") == core.font_key("Arial Bold") == ("arial", True, False)
    assert core.font_key("TimesNewRomanPS-BoldItalicMT") == core.font_key("Times New Roman Bold Italic") \
        == ("timesnewroman", True, True)
    assert core.font_key("Calibri-Light") == core.font_key("Calibri Light") == ("calibrilight", False, False)
    assert core.font_key("DejaVu Sans Book") == core.font_key("DejaVuSans") == ("dejavusans", False, False)


def test_replace_text_line_uses_installed_font(monkeypatch):
    ttf = next(iter(Path("/usr/share/fonts").rglob("DejaVuSans.ttf")), None) \
        if Path("/usr/share/fonts").exists() else None
    if ttf is None:
        pytest.skip("keine TTF-Schrift vorhanden")
    doc = fitz.open()
    p = doc.new_page()
    p.insert_font(fontname="dv", fontfile=str(ttf))
    p.insert_text((72, 140), "Grüße aus Köln", fontname="dv", fontsize=11)
    doc.subset_fonts()  # eingebettet nur als Teilmenge – wie in den meisten echten PDFs
    doc = fitz.open("pdf", doc.tobytes())
    line = core.text_lines(doc[0])[0]
    monkeypatch.setattr(core, "_system_fonts", {("dejavusans", False, False): ttf})
    assert core.replace_text_line(doc, line, "Köln grüßt Wien") == "system"
    assert [ln.text for ln in core.text_lines(doc[0])] == ["Köln grüßt Wien"]
    # ohne installierte Schrift: eingebauter Nachbau im selben Stil
    doc2 = fitz.open("pdf", doc.tobytes())
    monkeypatch.setattr(core, "_system_fonts", {})
    assert core.replace_text_line(doc2, core.text_lines(doc2[0])[0], "Hallo") == "helv"
