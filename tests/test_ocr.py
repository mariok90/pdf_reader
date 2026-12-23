"""Tests für die Texterkennung (pdfreader/ocr.py).

Die Textebene wird mit erfundenen Wörtern geprüft (ohne Erkennung). Die echte Erkennung läuft
mit der Texterkennung des Systems (Windows, macOS) oder Tesseract; fehlt jede, wird übersprungen."""
import io

import pymupdf as fitz
import pytest
from PIL import Image, ImageDraw, ImageFont

from pdfreader import core, ocr


def union(boxes):
    r = fitz.Rect(boxes[0])
    for b in boxes[1:]:
        r |= b
    return r


def words_rects(pt, word):
    i = pt.text.index(word)
    return union(pt.boxes[i:i + len(word)])


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_text_layer_matches_boxes_on_rotated_pages(rotation):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.set_rotation(rotation)
    words = [ocr.OcrWord("Rechnung", (100, 100, 200, 118)),
             ocr.OcrWord("Größe", (220, 100, 280, 118)),
             ocr.OcrWord("„Prüfung“", (100, 300, 210, 318))]
    scale = 2.0  # Bild hatte doppelte Auflösung
    assert ocr.add_text_layer(page, [ocr.OcrWord(w.text, tuple(v * scale for v in w.rect)) for w in words],
                              scale) == 3
    page = fitz.open("pdf", doc.tobytes())[0]
    pt = core.page_text(page)
    assert "Rechnung Größe" in pt.text and "„Prüfung“" in pt.text
    for w in words:
        got = words_rects(pt, w.text)
        want = fitz.Rect(w.rect)
        assert abs(got.x0 - want.x0) < 1.5 and abs(got.x1 - want.x1) < 3, (w.text, got, want)
        assert got.y0 < want.y1 and got.y1 > want.y0 and abs(got.y1 - want.y1) < 6, (w.text, got, want)
    # unsichtbar: die Seite sieht aus wie vorher (weiß)
    pix = page.get_pixmap(matrix=fitz.Matrix(0.3, 0.3))
    assert set(pix.samples) == {255}


def test_text_layer_with_cropbox_offset():
    doc = fitz.open()
    page = doc.new_page(width=600, height=800)
    page.set_cropbox(fitz.Rect(50, 60, 550, 760))
    ocr.add_text_layer(page, [ocr.OcrWord("Ausschnitt", (40, 40, 140, 58))], 1.0)
    pt = core.page_text(fitz.open("pdf", doc.tobytes())[0])
    got = words_rects(pt, "Ausschnitt")
    assert abs(got.x0 - 40) < 1.5 and abs(got.y1 - 58) < 6


def test_render_page_sizes():
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    img, scale = ocr.render_page(page, dpi=300, max_pixels=2600)
    assert max(img.width, img.height) <= 2600
    assert abs(scale - img.width / 595) < 1e-6
    assert len(img.bgra) == img.width * img.height * 4
    assert Image.open(io.BytesIO(img.png)).size == (img.width, img.height)
    page.set_rotation(90)
    img, _ = ocr.render_page(page, dpi=72)
    assert (img.width, img.height) == (842, 595)


def test_page_has_text():
    doc = fitz.open()
    p = doc.new_page()
    assert not ocr.page_has_text(p)
    p.insert_text((72, 72), "Das ist eine Seite mit richtigem Text darauf.")
    assert ocr.page_has_text(p)


class FakeEngine(ocr.OcrEngine):
    name = "Test"
    dpi = 72

    def __init__(self):
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return [ocr.OcrWord("Erkannt", (10, 10, 90, 26))]


def test_recognize_pages_skips_text_pages_and_cancels():
    doc = fitz.open()
    doc.new_page()
    doc.new_page().insert_text((72, 72), "Diese Seite hat schon genug echten Text.")
    doc.new_page()
    eng = FakeEngine()
    res = ocr.recognize_pages(doc, [0, 1, 2], eng)
    assert res.pages_done == [0, 2] and res.pages_skipped == [1] and res.words == 2
    assert "Erkannt" in doc[0].get_text()
    # ohne Überspringen wird auch die Seite mit Text erkannt
    res = ocr.recognize_pages(doc, [1], eng, skip_text_pages=False)
    assert res.pages_done == [1]
    # Abbruch vor der zweiten Seite
    seen = []
    doc2 = fitz.open()
    for _ in range(3):
        doc2.new_page()
    res = ocr.recognize_pages(doc2, [0, 1, 2], eng, progress=lambda n, total, i: seen.append(i) or n < 1)
    assert res.pages_done == [0] and seen == [0, 1]


def scanned_pdf(lines, sideways=False) -> fitz.Document:
    """Eine „gescannte“ Seite: Text nur als Bild, ohne Textebene.
    sideways: Bild quer eingescannt, Seite mit /Rotate 90 aufgerichtet (wie oft bei Scannern)."""
    W, H = 1240, 1754  # A4 mit 150 dpi
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 44)
    except OSError:
        try:
            font = ImageFont.truetype("arial.ttf", 44)
        except OSError:
            font = ImageFont.load_default(size=44)
    for n, line in enumerate(lines):
        d.text((120, 200 + n * 90), line, fill="black", font=font)
    if sideways:
        img = img.rotate(90, expand=True)  # gegen den Uhrzeigersinn
    buf = io.BytesIO()
    img.save(buf, "PNG")
    doc = fitz.open()
    page = doc.new_page(width=842, height=595) if sideways else doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buf.getvalue())
    if sideways:
        page.set_rotation(90)  # im Uhrzeigersinn: angezeigt steht der Text wieder aufrecht
    return doc


@pytest.fixture(scope="module")
def engine():
    eng = ocr.engine()
    if eng is None:
        pytest.skip("keine Texterkennung verfügbar: " + ocr.engine_error())
    print("Texterkennung:", eng.name, getattr(eng, "language", ""))
    return eng


def test_real_ocr_makes_scan_searchable(engine):
    doc = scanned_pdf(["Rechnung Nummer 4711", "Bitte überweisen Sie den Betrag", "bis zum Monatsende."])
    assert core.search_text(doc, "Rechnung") == []
    res = ocr.recognize_pages(doc, [0], engine)
    assert res.pages_done == [0] and res.words >= 8
    doc = fitz.open("pdf", doc.tobytes())
    hits = core.search_text(doc, "rechnung")
    assert len(hits) == 1
    # Treffer liegt dort, wo das Wort im Bild steht (x 120 px / 150 dpi * 72 ≈ 58 pt, y ≈ 96–118 pt)
    r = hits[0].rects[0]
    assert 45 < r.x0 < 75 and 85 < r.y0 < 125, r
    assert core.search_text(doc, "Monatsende")
    assert core.search_text(doc, "4711")


def test_real_ocr_on_rotated_page(engine):
    doc = scanned_pdf(["Drehung Testseite"], sideways=True)
    assert doc[0].rect.width < doc[0].rect.height  # angezeigt hochkant
    ocr.recognize_pages(doc, [0], engine)
    hits = core.search_text(fitz.open("pdf", doc.tobytes()), "Testseite")
    assert len(hits) == 1
    r = hits[0].rects[0]
    assert 85 < r.y0 < 125 and r.x0 > 100, r  # in angezeigten Koordinaten, wie bei der Hochkant-Seite


def test_selftest(engine):
    assert ocr.selftest() == 0
