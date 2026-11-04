"""PDF-Operationen ohne GUI: öffnen, zusammenführen, Seiten bearbeiten, Stempel setzen.

Alles hier ist bewusst unabhängig von Qt, damit es sich leicht testen lässt.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable, Sequence

import pymupdf as fitz
from PIL import Image, ImageChops, ImageOps

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".jfif"}
# Weitere Formate, die PyMuPDF direkt in PDF umwandeln kann.
DOCUMENT_EXTENSIONS = {".pdf", ".xps", ".oxps", ".epub", ".fb2", ".cbz", ".svg", ".txt"}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | DOCUMENT_EXTENSIONS

A4 = fitz.paper_rect("a4")
IMAGE_MARGIN = 28  # ca. 1 cm Rand, wenn Bilder auf A4 eingepasst werden


class PasswordRequired(Exception):
    """Das PDF ist verschlüsselt und braucht ein Passwort."""


def is_image(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def open_pdf(path: str | os.PathLike, password: str | None = None) -> fitz.Document:
    """Öffnet eine Datei als PDF-Dokument.

    Die Datei wird komplett in den Speicher gelesen, damit sie unter Windows nicht
    gesperrt bleibt und später überschrieben werden kann. Nicht-PDF-Formate
    (z. B. XPS, EPUB, Bilder) werden in ein PDF umgewandelt.
    """
    path = Path(path)
    data = path.read_bytes()
    ext = path.suffix.lower().lstrip(".") or "pdf"
    if is_image(path):
        return image_to_pdf(path, fit_a4=False)
    doc = fitz.open(stream=data, filetype=ext)
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            doc.close()
            raise PasswordRequired(str(path))
    if not doc.is_pdf:
        pdf_bytes = doc.convert_to_pdf()
        doc.close()
        doc = fitz.open("pdf", pdf_bytes)
    return doc


def _load_image_bytes(path: str | os.PathLike) -> tuple[bytes, int, int]:
    """Liest ein Bild, dreht es gemäß EXIF (Handyfotos) und liefert PNG/JPEG-Bytes + Größe."""
    with Image.open(path) as im:
        im.load()
        fixed = ImageOps.exif_transpose(im)
        width, height = fixed.size
        buf = io.BytesIO()
        if fixed.mode in ("RGBA", "LA", "P"):
            fixed.convert("RGBA").save(buf, format="PNG")
        else:
            fixed.convert("RGB").save(buf, format="JPEG", quality=92)
        return buf.getvalue(), width, height


def image_to_pdf(path: str | os.PathLike, fit_a4: bool = True) -> fitz.Document:
    """Erzeugt ein einseitiges PDF aus einem Bild.

    fit_a4=True: Bild wird mit Rand auf eine A4-Seite (Hoch- oder Querformat) eingepasst.
    fit_a4=False: Seite hat die Größe des Bildes (bei 96 dpi).
    """
    data, w, h = _load_image_bytes(path)
    out = fitz.open()
    if fit_a4:
        page_rect = A4 if h >= w else fitz.Rect(0, 0, A4.height, A4.width)
        page = out.new_page(width=page_rect.width, height=page_rect.height)
        m = IMAGE_MARGIN
        target = fitz.Rect(m, m, page_rect.width - m, page_rect.height - m)
    else:
        pw, ph = w * 72 / 96, h * 72 / 96
        page = out.new_page(width=pw, height=ph)
        target = page.rect
    page.insert_image(target, stream=data, keep_proportion=True)
    return out


def merge_files(paths: Sequence[str | os.PathLike], fit_images_a4: bool = True,
                passwords: dict[str, str] | None = None) -> fitz.Document:
    """Fügt PDFs, Bilder und andere unterstützte Dateien in der gegebenen Reihenfolge zusammen."""
    if not paths:
        raise ValueError("Keine Dateien ausgewählt.")
    passwords = passwords or {}
    out = fitz.open()
    for p in paths:
        if is_image(p):
            src = image_to_pdf(p, fit_a4=fit_images_a4)
        else:
            src = open_pdf(p, passwords.get(str(p)))
        out.insert_pdf(src)
        src.close()
    return out


def append_files(doc: fitz.Document, paths: Sequence[str | os.PathLike], fit_images_a4: bool = True,
                 at: int | None = None) -> None:
    """Hängt Dateien an ein offenes Dokument an (oder fügt sie ab Seite `at` ein)."""
    extra = merge_files(paths, fit_images_a4)
    start_at = -1 if at is None else at
    doc.insert_pdf(extra, start_at=start_at)
    extra.close()


_RANGE_RE = re.compile(r"^\s*(\d*)\s*(-)?\s*(\d*)\s*$")


def parse_page_ranges(text: str, page_count: int) -> list[int]:
    """Wandelt z. B. "1-3, 5, 8-" in 0-basierte Seitenindizes um (Reihenfolge bleibt erhalten).

    Wirft ValueError mit deutscher Meldung bei ungültiger Eingabe.
    """
    result: list[int] = []
    if not text.strip():
        raise ValueError("Bitte Seiten angeben, z. B. 1-3, 5")
    for part in text.replace(";", ",").split(","):
        if not part.strip():
            continue
        m = _RANGE_RE.match(part)
        if not m or (not m.group(1) and not m.group(3)):
            raise ValueError(f"Ungültige Angabe: „{part.strip()}“")
        a, dash, b = m.groups()
        if dash:
            start = int(a) if a else 1
            end = int(b) if b else page_count
        else:
            start = end = int(a)
        if start < 1 or end > page_count or start > end:
            raise ValueError(f"Seiten „{part.strip()}“ liegen außerhalb von 1–{page_count}")
        result.extend(range(start - 1, end))
    return result


def format_page_ranges(indices: Iterable[int]) -> str:
    """Gegenstück zu parse_page_ranges: [0,1,2,4] -> "1-3, 5"."""
    idx = sorted(set(indices))
    parts: list[str] = []
    i = 0
    while i < len(idx):
        j = i
        while j + 1 < len(idx) and idx[j + 1] == idx[j] + 1:
            j += 1
        parts.append(str(idx[i] + 1) if i == j else f"{idx[i] + 1}-{idx[j] + 1}")
        i = j + 1
    return ", ".join(parts)


def delete_pages(doc: fitz.Document, indices: Iterable[int]) -> None:
    idx = sorted(set(indices))
    if not idx:
        return
    if len(idx) >= doc.page_count:
        raise ValueError("Es kann nicht jede Seite gelöscht werden – mindestens eine muss übrig bleiben.")
    doc.delete_pages(idx)


def extract_pages(doc: fitz.Document, indices: Sequence[int]) -> fitz.Document:
    """Neues Dokument mit den angegebenen Seiten (in dieser Reihenfolge)."""
    out = fitz.open()
    for i in indices:
        out.insert_pdf(doc, from_page=i, to_page=i)
    return out


def split_into_single_pages(doc: fitz.Document, folder: str | os.PathLike, stem: str) -> list[Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    digits = max(2, len(str(doc.page_count)))
    paths = []
    for i in range(doc.page_count):
        single = extract_pages(doc, [i])
        target = folder / f"{stem}_Seite_{i + 1:0{digits}d}.pdf"
        save_pdf(single, target)
        single.close()
        paths.append(target)
    return paths


def rotate_pages(doc: fitz.Document, indices: Iterable[int], degrees: int) -> None:
    for i in set(indices):
        page = doc[i]
        page.set_rotation((page.rotation + degrees) % 360)


def reorder_pages(doc: fitz.Document, new_order: Sequence[int]) -> None:
    """new_order[k] = alter Index der Seite, die an Position k stehen soll."""
    if sorted(new_order) != list(range(doc.page_count)):
        raise ValueError("Ungültige Seitenreihenfolge")
    doc.select(list(new_order))


def make_white_transparent(png_bytes: bytes, threshold: int = 225) -> bytes:
    """Macht (fast) weiße Pixel transparent – praktisch für fotografierte Unterschriften."""
    with Image.open(io.BytesIO(png_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
        r, g, b, a = im.split()
        white = [c.point(lambda v: 255 if v >= threshold else 0) for c in (r, g, b)]
        mask = ImageChops.multiply(ImageChops.multiply(white[0], white[1]), white[2])
        im.putalpha(ImageChops.subtract(a, mask))
        bbox = im.getbbox()  # leeren Rand abschneiden
        if bbox:
            im = im.crop(bbox)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()


def load_signature(path: str | os.PathLike, remove_white: bool = False) -> bytes:
    """Liest ein Unterschriftsbild als PNG-Bytes (EXIF-gedreht, optional ohne weißen Hintergrund)."""
    with Image.open(path) as im:
        im.load()
        im = ImageOps.exif_transpose(im).convert("RGBA")
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        data = buf.getvalue()
    if remove_white:
        data = make_white_transparent(data)
    return data


def stamp_image(doc: fitz.Document, page_index: int, rect: fitz.Rect | Sequence[float],
                image_bytes: bytes) -> None:
    """Setzt ein Bild (z. B. Unterschrift) fest auf eine Seite.

    `rect` ist in den Koordinaten der Seite, wie sie angezeigt wird (also nach
    einer eventuellen Seitendrehung), in PDF-Punkten mit Ursprung oben links.
    """
    page = doc[page_index]
    r = fitz.Rect(rect) * page.derotation_matrix
    r.normalize()
    page.insert_image(r, stream=image_bytes, keep_proportion=True, rotate=page.rotation)


def save_pdf(doc: fitz.Document, path: str | os.PathLike) -> None:
    """Speichert sicher: erst in eine temporäre Datei, dann ersetzen."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=str(path.parent))
    os.close(fd)
    try:
        doc.save(tmp, garbage=3, deflate=True)
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def snapshot(doc: fitz.Document) -> bytes:
    return doc.tobytes(garbage=0, encryption=fitz.PDF_ENCRYPT_NONE)


def restore(data: bytes) -> fitz.Document:
    return fitz.open("pdf", data)
