"""Schwärzen: der Inhalt muss aus der Datei verschwinden, nicht nur überdeckt sein."""
import io

import pymupdf as fitz
from PIL import Image

from pdfreader import core, redaction


def make_secret_pdf(path, rotate=0):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 100), "Kontonummer GEHEIM4711 bitte", fontsize=12)
    page.insert_text((72, 140), "Diese Zeile bleibt sichtbar", fontsize=12)
    # rotes Bild unten
    buf = io.BytesIO()
    Image.new("RGB", (100, 100), (220, 0, 0)).save(buf, "PNG")
    page.insert_image(fitz.Rect(72, 300, 272, 500), stream=buf.getvalue())
    # Formularfeld mit vertraulichem Wert
    w = fitz.Widget()
    w.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    w.field_name = "iban"
    w.field_value = "FELDGEHEIM"
    w.rect = fitz.Rect(72, 600, 272, 620)
    page.add_widget(w)
    doc.new_page(width=595, height=842).insert_text((72, 100), "Seite zwei GEHEIM4711", fontsize=12)
    doc.set_metadata({"author": "Max Mustermann", "title": "Vertraulich"})
    if rotate:
        for p in doc:
            p.set_rotation(rotate)
    doc.save(path)
    return path


def raw_streams(path) -> bytes:
    """Alle (entpackten) Streams und Objekte der Datei hintereinander."""
    doc = fitz.open(path)
    out = []
    for x in range(1, doc.xref_length()):
        try:
            out.append(doc.xref_object(x).encode("latin-1", "replace"))
            if doc.xref_is_stream(x):
                out.append(doc.xref_stream(x) or b"")
        except Exception:  # noqa: BLE001
            pass
    out.append(open(path, "rb").read())
    return b"\n".join(out)


def word_rect(page, word):
    """Rechteck eines Worts in angezeigten Koordinaten."""
    for w in page.get_text("words"):
        if word in w[4]:
            return fitz.Rect(w[:4]) * page.rotation_matrix
    raise AssertionError(word)


def test_text_is_removed_from_file(tmp_path):
    src = make_secret_pdf(tmp_path / "a.pdf")
    doc = fitz.open(src)
    # Ein nur darübergemaltes Rechteck würde den Text hier nicht verstecken
    doc_fake = fitz.open(src)
    doc_fake[0].draw_rect(word_rect(doc_fake[0], "GEHEIM4711"), fill=(0, 0, 0))
    assert "GEHEIM4711" in doc_fake[0].get_text()
    r = word_rect(doc[0], "GEHEIM4711")
    res = redaction.apply_redactions(doc, [(0, r + (-1, -1, 1, 1))])
    assert res.areas == 1 and res.pages == (0,)
    out = tmp_path / "b.pdf"
    core.save_pdf(doc, out)

    again = fitz.open(out)
    text = again[0].get_text()
    assert "GEHEIM4711" not in text
    assert "Kontonummer" in text and "bitte" in text and "bleibt sichtbar" in text
    # nur Seite 1 ist geschwärzt: Seite 2 behält das Wort
    assert "GEHEIM4711" in again[1].get_text()
    # Fläche ist schwarz
    pix = again[0].get_pixmap(clip=r, dpi=72)
    assert pix.pixel(pix.width // 2, pix.height // 2) == (0, 0, 0)


def test_image_pixels_and_field_are_removed(tmp_path):
    src = make_secret_pdf(tmp_path / "a.pdf")
    doc = fitz.open(src)
    assert b"FELDGEHEIM" in raw_streams(src)
    res = redaction.apply_redactions(doc, [(0, fitz.Rect(100, 350, 200, 450)), (0, fitz.Rect(60, 595, 300, 625))])
    assert res.removed_fields == 1
    out = tmp_path / "b.pdf"
    core.save_pdf(doc, out)
    again = fitz.open(out)
    assert list(again[0].widgets()) == []
    assert b"FELDGEHEIM" not in raw_streams(out)
    # Bild: unter der Fläche schwarz, daneben noch rot – auch im Bild selbst, nicht nur überdeckt
    img = again[0].get_images(full=True)[0]
    pil = Image.open(io.BytesIO(again.extract_image(img[0])["image"])).convert("RGB")
    assert pil.getpixel((50, 50)) != (220, 0, 0)
    assert pil.getpixel((5, 5)) == (220, 0, 0)


def test_rotated_page_uses_displayed_coordinates(tmp_path):
    src = make_secret_pdf(tmp_path / "a.pdf", rotate=90)
    doc = fitz.open(src)
    r = word_rect(doc[0], "GEHEIM4711")  # angezeigte Koordinaten der gedrehten Seite
    assert r.width < r.height  # Text läuft auf der gedrehten Seite senkrecht
    redaction.apply_redactions(doc, [(0, r + (-1, -1, 1, 1))])
    text = doc[0].get_text()
    assert "GEHEIM4711" not in text and "Kontonummer" in text


def test_search_areas_and_hidden_info(tmp_path):
    src = make_secret_pdf(tmp_path / "a.pdf")
    doc = fitz.open(src)
    areas = redaction.search_areas(doc, "geheim4711")
    assert sorted(p for p, _ in areas) == [0, 1]
    redaction.apply_redactions(doc, areas)
    redaction.remove_hidden_info(doc)
    out = tmp_path / "b.pdf"
    core.save_pdf(doc, out)
    assert b"Mustermann" in raw_streams(src)
    data = raw_streams(out)
    assert all("GEHEIM4711" not in p.get_text() for p in fitz.open(out))
    assert b"Mustermann" not in data
    assert not fitz.open(out).metadata.get("author")


def test_links_and_annotations_under_area_are_removed(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(50, 50, 150, 70), "uri": "https://geheim.example"})
    page.add_text_annot((300, 300), "Notiz GEHEIM")
    doc = fitz.open("pdf", doc.tobytes())
    res = redaction.apply_redactions(doc, [(0, fitz.Rect(40, 40, 160, 80)), (0, fitz.Rect(290, 290, 330, 330))])
    assert res.removed_links == 1 and res.removed_annots == 1
    assert doc[0].get_links() == [] and list(doc[0].annots()) == []


def test_tiny_and_invalid_areas_are_ignored():
    doc = fitz.open()
    doc.new_page()
    res = redaction.apply_redactions(doc, [(0, fitz.Rect(10, 10, 10.5, 50)), (5, fitz.Rect(0, 0, 50, 50))])
    assert res.areas == 0 and res.pages == ()


def test_text_areas_from_selection(tmp_path):
    src = make_secret_pdf(tmp_path / "a.pdf")
    doc = fitz.open(src)
    pt = core.page_text(doc[0])
    start = pt.text.index("GEHEIM4711")
    areas = redaction.text_areas(pt, 0, start, start + len("GEHEIM4711"))
    assert len(areas) == 1
    redaction.apply_redactions(doc, areas)
    assert "GEHEIM4711" not in doc[0].get_text()
    assert "Kontonummer" in doc[0].get_text()
