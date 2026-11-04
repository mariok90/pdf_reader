import io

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
