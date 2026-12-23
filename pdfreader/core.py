"""PDF-Operationen ohne GUI: öffnen, zusammenführen, Seiten bearbeiten, Stempel setzen.

Alles hier ist bewusst unabhängig von Qt, damit es sich leicht testen lässt.
"""
from __future__ import annotations

import io
import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass, field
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


@dataclass
class SavedSignature:
    """Eine gespeicherte Unterschrift der Bibliothek."""

    id: str
    name: str
    path: Path


class SignatureLibrary:
    """Gespeicherte Unterschriften in einem Ordner: je eine PNG-Datei plus `index.json`
    mit Reihenfolge und Namen. Bilder werden beim Hinzufügen fertig aufbereitet abgelegt
    (eigene Kopie), damit sie auch dann bleiben, wenn die Originaldatei weg ist."""

    INDEX = "index.json"

    def __init__(self, folder: str | os.PathLike):
        self.folder = Path(folder)

    def _read(self) -> list[dict]:
        try:
            data = json.loads((self.folder / self.INDEX).read_text(encoding="utf-8"))
            return [d for d in data if isinstance(d, dict) and "id" in d and "file" in d]
        except (OSError, ValueError, TypeError):
            return []

    def _write(self, data: list[dict]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / (self.INDEX + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.folder / self.INDEX)

    def entries(self) -> list[SavedSignature]:
        out = []
        for d in self._read():
            p = self.folder / d["file"]
            if p.is_file():
                out.append(SavedSignature(d["id"], d.get("name") or "Unterschrift", p))
        return out

    def get(self, sig_id: str | None) -> SavedSignature | None:
        return next((e for e in self.entries() if e.id == sig_id), None)

    def data(self, sig_id: str) -> bytes:
        e = self.get(sig_id)
        if e is None:
            raise KeyError(sig_id)
        return e.path.read_bytes()

    def _default_name(self) -> str:
        names = {e.name for e in self.entries()}
        n = 1
        while f"Unterschrift {n}" in names:
            n += 1
        return f"Unterschrift {n}"

    def add(self, png_bytes: bytes, name: str | None = None) -> SavedSignature:
        """Neue Unterschrift (PNG-Bytes) ans Ende der Liste anhängen."""
        with Image.open(io.BytesIO(png_bytes)) as im:  # prüfen, ob es ein Bild ist
            im.verify()
        sig_id = uuid.uuid4().hex[:12]
        fname = f"sig_{sig_id}.png"
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / fname).write_bytes(png_bytes)
        name = (name or "").strip() or self._default_name()
        data = self._read()
        data.append({"id": sig_id, "name": name, "file": fname})
        self._write(data)
        return SavedSignature(sig_id, name, self.folder / fname)

    def add_from_file(self, path: str | os.PathLike, remove_white: bool = True,
                      name: str | None = None) -> SavedSignature:
        return self.add(load_signature(path, remove_white), name)

    def rename(self, sig_id: str, name: str) -> None:
        name = name.strip()
        if not name:
            return
        data = self._read()
        for d in data:
            if d["id"] == sig_id:
                d["name"] = name
        self._write(data)

    def remove(self, sig_id: str) -> None:
        data = self._read()
        for d in data:
            if d["id"] == sig_id:
                try:
                    (self.folder / d["file"]).unlink()
                except OSError:
                    pass
        self._write([d for d in data if d["id"] != sig_id])

    def move(self, sig_id: str, step: int) -> None:
        """Eintrag in der Liste nach oben (-1) oder unten (+1) schieben."""
        data = self._read()
        i = next((k for k, d in enumerate(data) if d["id"] == sig_id), None)
        if i is None:
            return
        j = max(0, min(len(data) - 1, i + step))
        data.insert(j, data.pop(i))
        self._write(data)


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


# ====================================================================== Formulare
FIELD_TEXT, FIELD_CHECKBOX, FIELD_RADIO, FIELD_COMBO, FIELD_LIST, FIELD_SIGNATURE = (
    "text", "checkbox", "radio", "combo", "list", "signature")
_FIELD_KINDS = {
    fitz.PDF_WIDGET_TYPE_TEXT: FIELD_TEXT,
    fitz.PDF_WIDGET_TYPE_CHECKBOX: FIELD_CHECKBOX,
    fitz.PDF_WIDGET_TYPE_RADIOBUTTON: FIELD_RADIO,
    fitz.PDF_WIDGET_TYPE_COMBOBOX: FIELD_COMBO,
    fitz.PDF_WIDGET_TYPE_LISTBOX: FIELD_LIST,
    fitz.PDF_WIDGET_TYPE_SIGNATURE: FIELD_SIGNATURE,
}
_FF_READ_ONLY = 1
_FF_MULTILINE = 1 << 12
_FF_COMBO_EDIT = 1 << 18


@dataclass
class FormField:
    """Ein ausfüllbares Feld einer PDF (AcroForm-Widget)."""

    page: int
    xref: int
    kind: str
    name: str
    value: str | bool
    rect: fitz.Rect  # wie angezeigt (nach Seitendrehung), PDF-Punkte, Ursprung oben links
    options: list[str] = field(default_factory=list)
    multiline: bool = False
    editable_choice: bool = False
    read_only: bool = False
    font_size: float = 0.0  # 0 = automatisch
    max_len: int = 0


def _field_from_widget(page_index: int, page: fitz.Page, w: fitz.Widget) -> FormField | None:
    kind = _FIELD_KINDS.get(w.field_type)
    if kind is None:
        return None
    flags = w.field_flags or 0
    rect = fitz.Rect(w.rect) * page.rotation_matrix
    rect.normalize()
    if kind in (FIELD_CHECKBOX, FIELD_RADIO):
        value: str | bool = w.field_value not in (None, "", False, "Off", "False")
        # PyMuPDF liefert bei selbst erzeugten Radio-Feldern teils "False" als Ein-Zustand
        if kind == FIELD_RADIO and w.field_value == "False":
            value = (page.parent.xref_get_key(w.xref, "AS")[1] or "/Off") != "/Off"
    else:
        value = "" if w.field_value is None else str(w.field_value)
    options = []
    for opt in w.choice_values or []:
        # Optionen können Paare (Exportwert, Anzeige) sein
        options.append(str(opt[1] if isinstance(opt, (list, tuple)) and len(opt) > 1 else
                           opt[0] if isinstance(opt, (list, tuple)) else opt))
    return FormField(
        page=page_index, xref=w.xref, kind=kind, name=w.field_name or "", value=value, rect=rect,
        options=options, multiline=bool(flags & _FF_MULTILINE),
        editable_choice=bool(flags & _FF_COMBO_EDIT), read_only=bool(flags & _FF_READ_ONLY),
        font_size=float(w.text_fontsize or 0), max_len=int(w.text_maxlen or 0))


def form_fields(doc: fitz.Document) -> list[FormField]:
    """Alle Formularfelder, sortiert nach Seite und Lesereihenfolge (oben→unten, links→rechts)."""
    result: list[FormField] = []
    if not doc.is_pdf or not doc.is_form_pdf:
        return result
    for i in range(doc.page_count):
        page = doc[i]
        page_fields = [f for w in page.widgets() if (f := _field_from_widget(i, page, w))]
        page_fields.sort(key=lambda f: (round(f.rect.y0 / 4), f.rect.x0))
        result.extend(page_fields)
    return result


def set_field_value(doc: fitz.Document, page_index: int, xref: int, value: str | bool) -> None:
    """Setzt den Wert eines Formularfelds und erzeugt dessen Darstellung neu.

    Text/Auswahl: Zeichenkette. Kontrollkästchen/Optionsfeld: True/False.
    Bei Optionsfeldern werden die anderen Knöpfe derselben Gruppe ausgeschaltet.
    """
    page = doc[page_index]
    for w in page.widgets():
        if w.xref != xref:
            continue
        if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
            w.field_value = w.on_state() if value else "Off"
            if w.field_value is True:  # kein benannter Ein-Zustand vorhanden
                w.field_value = "Yes"
        elif w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
            w.field_value = bool(value)
        else:
            w.field_value = "" if value is None else str(value)
        w.update()
        return
    raise KeyError(f"Formularfeld {xref} auf Seite {page_index + 1} nicht gefunden")


# ====================================================================== Text & Symbole
TEXT_FONT_NAME = "FillHelv"
TEXT_ASCENT = 0.905  # Anteil der Schriftgröße bis zur Grundlinie (wie Arial/Helvetica)
TEXT_LINE_HEIGHT = 1.15


def insert_text_box(doc: fitz.Document, page_index: int, top_left: fitz.Point | Sequence[float],
                    text: str, fontsize: float = 11, color: Sequence[float] = (0, 0, 0),
                    ascent: float = TEXT_ASCENT, line_height: float = TEXT_LINE_HEIGHT) -> None:
    """Schreibt (mehrzeiligen) Text fest auf die Seite.

    `top_left` ist die linke obere Ecke der ersten Zeile in Anzeige-Koordinaten (nach Seitendrehung).
    Die Schrift (Helvetica-Nachbau) wird eingebettet, damit Umlaute, ß, €, „“ usw. funktionieren.
    """
    lines = text.rstrip("\n").split("\n")
    if not text.strip():
        return
    page = doc[page_index]
    page.insert_font(fontname=TEXT_FONT_NAME, fontbuffer=fitz.Font("helv").buffer)
    x, y = fitz.Point(top_left)
    for i, line in enumerate(lines):
        if not line:
            continue
        origin = fitz.Point(x, y + fontsize * (ascent + i * line_height)) * page.derotation_matrix
        page.insert_text(origin, line, fontname=TEXT_FONT_NAME, fontsize=fontsize, color=tuple(color),
                         rotate=page.rotation)


SYMBOLS = {  # Schlüssel -> Anzeigename
    "check": "Haken",
    "cross": "Kreuz",
    "dot": "Punkt",
    "circle": "Kreis",
}


@dataclass
class SymbolStroke:
    points: list[tuple[float, float]]
    width: float = 0.0  # Linienstärke; 0 = gefüllte Fläche
    ellipse: bool = False  # points = [links oben, rechts unten]


def symbol_strokes(kind: str, rect: fitz.Rect | Sequence[float]) -> list[SymbolStroke]:
    """Geometrie eines Symbols im Rechteck – genutzt für die Vorschau und für die PDF."""
    r = fitz.Rect(rect)
    w, h = r.width, r.height
    m = min(w, h)

    def P(fx, fy):
        return (r.x0 + fx * w, r.y0 + fy * h)

    if kind == "check":
        return [SymbolStroke([P(0.1, 0.55), P(0.4, 0.85), P(0.92, 0.12)], width=max(0.8, m * 0.13))]
    if kind == "cross":
        lw = max(0.8, m * 0.12)
        return [SymbolStroke([P(0.15, 0.15), P(0.85, 0.85)], width=lw),
                SymbolStroke([P(0.85, 0.15), P(0.15, 0.85)], width=lw)]
    if kind == "dot":
        return [SymbolStroke([P(0.2, 0.2), P(0.8, 0.8)], width=0, ellipse=True)]
    if kind == "circle":
        lw = max(0.8, min(2.0, m * 0.06))
        return [SymbolStroke([(r.x0 + lw / 2, r.y0 + lw / 2), (r.x1 - lw / 2, r.y1 - lw / 2)],
                             width=lw, ellipse=True)]
    raise ValueError(f"Unbekanntes Symbol: {kind}")


def draw_symbol(doc: fitz.Document, page_index: int, kind: str, rect: fitz.Rect | Sequence[float],
                color: Sequence[float] = (0, 0, 0)) -> None:
    """Zeichnet ein Symbol (Haken, Kreuz, …) als Vektorgrafik fest auf die Seite.

    `rect` in Anzeige-Koordinaten (nach Seitendrehung).
    """
    page = doc[page_index]
    m = page.derotation_matrix
    color = tuple(color)
    shape = page.new_shape()
    for st in symbol_strokes(kind, rect):
        pts = [fitz.Point(p) * m for p in st.points]
        if st.ellipse:
            er = fitz.Rect(pts[0], pts[1])
            er.normalize()
            shape.draw_oval(er)
        else:
            shape.draw_polyline(pts)
        if st.width:
            shape.finish(color=color, width=st.width, lineCap=1, lineJoin=1, closePath=False)
        else:
            shape.finish(color=None, fill=color)
    shape.commit()


# ---------------------------------------------------------------------------- Textsuche
@dataclass
class PageText:
    """Text einer Seite mit Position jedes Zeichens (in Koordinaten der angezeigten Seite).

    Leerraum ist auf ein Leerzeichen zusammengefasst, Zeilenumbrüche zählen als Leerzeichen.
    `lower` hat dieselbe Länge wie `text`, damit Treffer direkt auf Zeichen abbildbar sind."""
    text: str
    lower: str
    boxes: list[fitz.Rect]
    lines: list[int]  # laufende Zeilennummer je Zeichen


@dataclass
class SearchHit:
    page: int
    rects: list[fitz.Rect]  # ein Rechteck je Zeile, über die der Treffer läuft


def _fold(ch: str) -> str:
    low = ch.lower()
    return low if len(low) == 1 else ch


def page_text(page: fitz.Page) -> PageText:
    chars: list[str] = []
    boxes: list[fitz.Rect] = []
    lines: list[int] = []
    mat = page.rotation_matrix
    line_no = 0
    raw = page.get_text("rawdict", flags=fitz.TEXT_MEDIABOX_CLIP)
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            line_no += 1
            if chars and chars[-1] != " ":  # Zeilenwechsel wie ein Leerzeichen behandeln
                chars.append(" ")
                boxes.append(boxes[-1])
                lines.append(lines[-1])
            for span in line.get("spans", []):
                for c in span.get("chars", []):
                    ch = c["c"]
                    if ch.isspace() or ch == "\u00ad":  # weiches Trennzeichen ignorieren
                        if ch == "\u00ad" or not chars or chars[-1] == " ":
                            continue
                        ch = " "
                    chars.append(ch)
                    boxes.append(fitz.Rect(c["bbox"]) * mat)
                    lines.append(line_no)
    text = "".join(chars)
    return PageText(text, "".join(_fold(c) for c in text), boxes, lines)


def _normalize_query(query: str) -> str:
    return "".join(_fold(c) for c in " ".join(query.split()))


def char_at(pt: PageText, point: fitz.Point | Sequence[float], snap: bool = True) -> int | None:
    """Index des Zeichens an `point` (Seitenkoordinaten).

    Mit `snap` wird außerhalb des Textes das nächstgelegene Zeichen genommen (zum Markieren mit der
    Maus); ohne `snap` nur ein Zeichen, dessen Rechteck den Punkt enthält (für den Text-Mauszeiger)."""
    if not pt.boxes:
        return None
    x, y = float(point[0]), float(point[1])
    best, best_d = None, None
    for i, r in enumerate(pt.boxes):
        if pt.text[i] == " " and i > 0 and pt.lines[i] != pt.lines[i - 1]:
            continue
        if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1:
            return i
        if not snap:
            continue
        # Abstand: senkrecht stark gewichtet, damit die richtige Zeile gewinnt
        dy = 0.0 if r.y0 <= y <= r.y1 else min(abs(y - r.y0), abs(y - r.y1))
        dx = 0.0 if r.x0 <= x <= r.x1 else min(abs(x - r.x0), abs(x - r.x1))
        d = dy * 10 + dx
        if best_d is None or d < best_d:
            best, best_d = i, d
    if best is not None and pt.boxes[best].x1 < x and (
            best + 1 == len(pt.boxes) or pt.lines[best + 1] == pt.lines[best]):
        best += 1  # rechts neben einem Zeichen: Auswahl schließt es ein (kann len(text) sein)
    return best


def word_bounds(pt: PageText, index: int) -> tuple[int, int]:
    """[start, ende) des Wortes um `index` (für Doppelklick)."""
    def is_word(c: str) -> bool:
        return c.isalnum() or c in "_-@.'’"
    n = len(pt.text)
    if not (0 <= index < n) or not is_word(pt.text[index]):
        return index, min(index + 1, n)
    a = index
    while a > 0 and is_word(pt.text[a - 1]) and pt.lines[a - 1] == pt.lines[index]:
        a -= 1
    b = index + 1
    while b < n and is_word(pt.text[b]) and pt.lines[b] == pt.lines[index]:
        b += 1
    while b > a + 1 and pt.text[b - 1] in ".-'’":  # Satzzeichen am Ende nicht mitnehmen
        b -= 1
    return a, b


def line_rects(pt: PageText, start: int, end: int) -> list[fitz.Rect]:
    """Ein Rechteck je Zeile für die Zeichen [start, end) (Markierung zeichnen)."""
    rects: list[fitz.Rect] = []
    cur_line = None
    for i in range(max(0, start), min(end, len(pt.text))):
        if pt.text[i] == " " and (i == start or i == end - 1 or pt.lines[i] != pt.lines[i - 1]):
            continue
        if pt.lines[i] != cur_line:
            rects.append(fitz.Rect(pt.boxes[i]))
            cur_line = pt.lines[i]
        else:
            rects[-1] |= pt.boxes[i]
    return rects


def text_range(pt: PageText, start: int, end: int) -> str:
    """Text der Zeichen [start, end), Zeilenwechsel als Zeilenumbruch."""
    out: list[str] = []
    for i in range(max(0, start), min(end, len(pt.text))):
        ch = pt.text[i]
        if ch == " " and i + 1 < len(pt.text) and pt.lines[i + 1] != pt.lines[i]:
            ch = "\n"  # das eingefügte Leerzeichen am Zeilenende
        out.append(ch)
    return "".join(out).strip(" ")


def find_in_page(pt: PageText, page_index: int, query: str) -> list[SearchHit]:
    """Alle Fundstellen von `query` (Groß-/Kleinschreibung egal, auch bei Umlauten)."""
    q = _normalize_query(query)
    hits: list[SearchHit] = []
    if not q:
        return hits
    start = pt.lower.find(q)
    while start >= 0:
        end = start + len(q)
        rects = line_rects(pt, start, end)
        if rects:
            hits.append(SearchHit(page_index, rects))
        start = pt.lower.find(q, end)
    return hits


def search_text(doc: fitz.Document, query: str, cache: dict[int, PageText] | None = None) -> list[SearchHit]:
    """Durchsucht alle Seiten. `cache` (Seite -> PageText) spart das erneute Auslesen."""
    hits: list[SearchHit] = []
    for i in range(doc.page_count):
        pt = cache.get(i) if cache is not None else None
        if pt is None:
            pt = page_text(doc[i])
            if cache is not None:
                cache[i] = pt
        hits.extend(find_in_page(pt, i, query))
    return hits


# ---------------------------------------------------------------------------- Kommentare
# Kommentare sind echte PDF-Anmerkungen: Acrobat, Vorschau & Co. zeigen sie ebenfalls an, und sie
# bleiben nach dem Speichern bearbeit- und löschbar. Alle Koordinaten hier sind Anzeige-Koordinaten
# (nach Seitendrehung), wie bei stamp_image.
COMMENT_KINDS = {  # Werkzeug -> Anzeigename
    "highlight": "Hervorhebung",
    "underline": "Unterstreichung",
    "strikeout": "Durchstreichung",
    "note": "Notiz",
    "ink": "Freihand",
}
_ANNOT_KIND = {
    fitz.PDF_ANNOT_HIGHLIGHT: "highlight",
    fitz.PDF_ANNOT_UNDERLINE: "underline",
    fitz.PDF_ANNOT_STRIKE_OUT: "strikeout",
    fitz.PDF_ANNOT_SQUIGGLY: "underline",
    fitz.PDF_ANNOT_TEXT: "note",
    fitz.PDF_ANNOT_INK: "ink",
    fitz.PDF_ANNOT_FREE_TEXT: "text",
    fitz.PDF_ANNOT_SQUARE: "shape",
    fitz.PDF_ANNOT_CIRCLE: "shape",
    fitz.PDF_ANNOT_LINE: "shape",
    fitz.PDF_ANNOT_POLYGON: "shape",
    fitz.PDF_ANNOT_POLY_LINE: "shape",
    fitz.PDF_ANNOT_STAMP: "shape",
}
_MARKUP = ("highlight", "underline", "strikeout")
COMMENT_COLORS = [("Gelb", "#ffd400"), ("Grün", "#2fb344"), ("Blau", "#1a73e8"), ("Rosa", "#ff5fa2"),
                  ("Orange", "#ff8c1a"), ("Rot", "#e02424"), ("Schwarz", "#000000")]
COMMENT_DEFAULT_COLORS = {"highlight": "#ffd400", "underline": "#2fb344", "strikeout": "#e02424",
                          "note": "#ffd400", "ink": "#1a73e8"}
NOTE_SIZE = 16.0  # Kantenlänge des Notiz-Symbols in Punkten


def comment_author() -> str:
    try:
        import getpass
        return getpass.getuser()
    except Exception:  # noqa: BLE001
        return ""


@dataclass
class Comment:
    page: int
    xref: int
    kind: str  # Schlüssel aus COMMENT_KINDS, "text" (Textfeld) oder "shape" (Form, Stempel)
    rects: list[fitz.Rect]  # Anzeige-Koordinaten; Markierungen: ein Rechteck je Zeile
    content: str = ""
    color: tuple[float, float, float] | None = None
    author: str = ""
    marked_text: str = ""  # bei Markierungen: der markierte Text

    @property
    def rect(self) -> fitz.Rect:
        r = fitz.Rect(self.rects[0])
        for x in self.rects[1:]:
            r |= x
        return r

    @property
    def label(self) -> str:
        return COMMENT_KINDS.get(self.kind, {"text": "Textfeld", "shape": "Zeichnung"}.get(self.kind, "Kommentar"))


def _to_page(page: fitz.Page, r: fitz.Rect) -> fitz.Rect:
    q = fitz.Rect(r) * page.derotation_matrix
    q.normalize()
    return q


def _finish_annot(annot: fitz.Annot, color: Sequence[float], content: str = "",
                  opacity: float | None = None) -> int:
    annot.set_colors(stroke=tuple(color))
    annot.set_info(title=comment_author(), content=content)
    if opacity is not None:
        annot.set_opacity(opacity)
    annot.update()
    return annot.xref


def add_markup(doc: fitz.Document, page_index: int, kind: str, rects: Sequence[fitz.Rect],
               color: Sequence[float]) -> int | None:
    """Text hervorheben, unterstreichen oder durchstreichen. `rects`: ein Rechteck je Zeile."""
    if kind not in _MARKUP:
        raise ValueError(kind)
    page = doc[page_index]
    quads = [_to_page(page, r).quad for r in rects if not fitz.Rect(r).is_empty]
    if not quads:
        return None
    add = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
           "strikeout": page.add_strikeout_annot}[kind]
    return _finish_annot(add(quads=quads), color)


def add_note(doc: fitz.Document, page_index: int, point: fitz.Point | Sequence[float], text: str,
             color: Sequence[float] = (1, 0.85, 0.2)) -> int:
    """Notiz (Haftnotiz-Symbol) mit dem Mittelpunkt an `point`."""
    page = doc[page_index]
    x, y = float(point[0]), float(point[1])
    r = _to_page(page, fitz.Rect(x - NOTE_SIZE / 2, y - NOTE_SIZE / 2, x + NOTE_SIZE / 2, y + NOTE_SIZE / 2))
    # nicht über den Seitenrand hinaus
    pr = page.rect * page.derotation_matrix
    pr.normalize()
    dx = max(pr.x0 - r.x0, 0) - max(r.x1 - pr.x1, 0)
    dy = max(pr.y0 - r.y0, 0) - max(r.y1 - pr.y1, 0)
    pos = fitz.Point(r.x0 + dx, r.y0 + dy)
    annot = page.add_text_annot(pos, text, icon="Comment")
    # Wo das Symbol auf gedrehten Seiten landet, hängt von der PyMuPDF-Version ab: nachmessen und
    # notfalls an die gewünschte Stelle versetzen.
    want = (r + (dx, dy, dx, dy)) * page.rotation_matrix
    got = fitz.Rect(annot.rect) * page.rotation_matrix
    want.normalize()
    got.normalize()
    shift = fitz.Point((want.x0 + want.x1 - got.x0 - got.x1) / 2, (want.y0 + want.y1 - got.y0 - got.y1) / 2)
    if abs(shift.x) + abs(shift.y) > 0.5:
        m = page.derotation_matrix
        v = (got.tl + shift) * m - got.tl * m
        page.delete_annot(annot)
        annot = page.add_text_annot(pos + v, text, icon="Comment")
    return _finish_annot(annot, color, text)


def add_ink(doc: fitz.Document, page_index: int, strokes: Sequence[Sequence[Sequence[float]]],
            color: Sequence[float] = (0.1, 0.3, 0.9), width: float = 2.0) -> int | None:
    """Freihand-Linie(n). `strokes`: Liste von Punktlisten."""
    page = doc[page_index]
    m = page.derotation_matrix
    lines = [[tuple(fitz.Point(p) * m) for p in s] for s in strokes if len(s) >= 2]
    if not lines:
        return None
    annot = page.add_ink_annot(lines)
    annot.set_border(width=width)
    return _finish_annot(annot, color)


def _annot_rects(page: fitz.Page, annot: fitz.Annot, kind: str) -> list[fitz.Rect]:
    mat = page.rotation_matrix
    if kind in _MARKUP:
        v = annot.vertices or []
        rects = []
        for i in range(0, len(v) - 3, 4):
            r = fitz.Quad(v[i:i + 4]).rect * mat
            r.normalize()
            rects.append(r)
        if rects:
            return rects
    r = fitz.Rect(annot.rect) * mat
    r.normalize()
    return [r]


def page_comments(page: fitz.Page) -> list[Comment]:
    out = []
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "Highlight annotations have no Rect property"
        for a in page.annots():
            kind = _ANNOT_KIND.get(a.type[0])
            if kind is None:
                continue
            info = a.info
            col = a.colors.get("stroke") or a.colors.get("fill")
            rects = _annot_rects(page, a, kind)
            marked = ""
            if kind in _MARKUP:
                parts = [page.get_textbox(_to_page(page, r)).strip() for r in rects]
                marked = " ".join(" ".join(p.split()) for p in parts if p)
            out.append(Comment(page.number, a.xref, kind, rects, info.get("content", "") or "",
                               tuple(col) if col else None, info.get("title", "") or "", marked))
    return out


def comments(doc: fitz.Document) -> list[Comment]:
    out: list[Comment] = []
    for page in doc:
        out.extend(page_comments(page))
    return out


def comment_at(items: Sequence[Comment], point: fitz.Point | Sequence[float],
               tolerance: float = 2.0) -> Comment | None:
    """Oberster Kommentar an `point` (die zuletzt gezeichneten liegen oben)."""
    x, y = float(point[0]), float(point[1])
    for c in reversed(items):
        tol = max(tolerance, 4.0) if c.kind == "ink" else tolerance
        for r in c.rects:
            if r.x0 - tol <= x <= r.x1 + tol and r.y0 - tol <= y <= r.y1 + tol:
                return c
    return None


def _annot(doc: fitz.Document, page_index: int, xref: int) -> tuple[fitz.Page, fitz.Annot]:
    page = doc[page_index]  # die Seite muss leben, solange die Anmerkung benutzt wird
    a = page.load_annot(xref)
    if a is None:
        raise KeyError(xref)
    return page, a


def delete_comment(doc: fitz.Document, page_index: int, xref: int) -> None:
    page, a = _annot(doc, page_index, xref)
    page.delete_annot(a)


def set_comment_text(doc: fitz.Document, page_index: int, xref: int, text: str) -> None:
    _page, a = _annot(doc, page_index, xref)
    a.set_info(content=text)
    a.update()


def set_comment_color(doc: fitz.Document, page_index: int, xref: int, color: Sequence[float]) -> None:
    _page, a = _annot(doc, page_index, xref)
    a.set_colors(stroke=tuple(color))
    a.update()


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
