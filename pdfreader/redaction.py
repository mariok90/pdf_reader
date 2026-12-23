"""Schwärzen: Inhalte unter markierten Flächen endgültig aus der PDF entfernen (ohne Qt).

Anders als ein schwarzes Rechteck, das nur darüber gemalt wird, löscht das Schwärzen den Text
(auch unsichtbaren OCR-Text), die Bildpunkte und ganz verdeckte Grafiken unter der Fläche aus der
Datei. Auch Formularfelder, Kommentare und Links, die eine Fläche berühren, werden entfernt.
Beim Speichern (core.save_pdf, garbage=3) fallen die alten, nicht mehr benutzten Objekte weg.

Alle Rechtecke sind in den Koordinaten der Seite, wie sie angezeigt wird (nach einer Seitendrehung),
in PDF-Punkten mit Ursprung oben links – wie bei core.stamp_image.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable, Sequence

import pymupdf as fitz

from . import core

BLACK = (0.0, 0.0, 0.0)
MIN_SIZE = 1.0  # kleinere Flächen (in Punkten) werden ignoriert
SEARCH_PADDING = 1.0  # Treffer etwas größer schwärzen, damit Ober-/Unterlängen sicher weg sind


@dataclass
class RedactResult:
    areas: int = 0  # geschwärzte Flächen
    pages: tuple[int, ...] = ()  # betroffene Seiten (0-basiert, sortiert)
    removed_fields: int = 0
    removed_annots: int = 0
    removed_links: int = 0


def _to_page(page: fitz.Page, rect: fitz.Rect | Sequence[float]) -> fitz.Rect:
    """Angezeigte Koordinaten -> ungedrehte Seitenkoordinaten, auf die Seite begrenzt."""
    r = fitz.Rect(rect) * page.derotation_matrix
    r.normalize()
    return r & page.mediabox if not page.mediabox.is_empty else r


def _touches(r: fitz.Rect, areas: list[fitz.Rect]) -> bool:
    return any(r.intersects(a) for a in areas)


def apply_redactions(doc: fitz.Document, areas: Iterable[tuple[int, fitz.Rect | Sequence[float]]],
                     fill: Sequence[float] | None = BLACK) -> RedactResult:
    """Schwärzt die Flächen [(Seite, Rechteck)] endgültig.

    Entfernt Text, der eine Fläche berührt, macht Bildpunkte darunter schwarz, löscht ganz verdeckte
    Vektorgrafik und füllt die Fläche mit `fill` (None = ohne Füllung, also weiß/transparent)."""
    by_page: dict[int, list[fitz.Rect]] = defaultdict(list)
    for page_index, rect in areas:
        if not 0 <= page_index < doc.page_count:
            continue
        r = _to_page(doc[page_index], rect)
        if r.is_empty or r.width < MIN_SIZE or r.height < MIN_SIZE:
            continue
        by_page[page_index].append(r)

    result = RedactResult()
    for page_index in sorted(by_page):
        page = doc[page_index]
        rects = by_page[page_index]
        # Formularfelder, Kommentare und Links unter der Fläche würden den Inhalt sonst behalten
        for w in list(page.widgets() or []):
            if _touches(fitz.Rect(w.rect), rects):
                page.delete_widget(w)
                result.removed_fields += 1
        for annot in list(page.annots() or []):
            if annot.type[0] != fitz.PDF_ANNOT_REDACT and _touches(fitz.Rect(annot.rect), rects):
                page.delete_annot(annot)
                result.removed_annots += 1
        for link in page.get_links():
            if _touches(fitz.Rect(link["from"]), rects):  # wie Widgets/Kommentare: ungedreht
                page.delete_link(link)
                result.removed_links += 1
        for r in rects:
            page.add_redact_annot(r, fill=fill, cross_out=False)
        try:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS,
                                  graphics=getattr(fitz, "PDF_REDACT_LINE_ART_REMOVE_IF_COVERED", 1),
                                  text=getattr(fitz, "PDF_REDACT_TEXT_REMOVE", 0))
        except TypeError:  # ältere PyMuPDF-Versionen ohne `graphics`/`text`
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        result.areas += len(rects)
    result.pages = tuple(sorted(by_page))
    return result


def remove_hidden_info(doc: fitz.Document) -> None:
    """Versteckte Informationen entfernen: Dokumenteigenschaften (Autor, Titel …), XML-Metadaten,
    angehängte und eingebettete Dateien, Skripte und eingebettete Vorschaubilder.
    Sichtbarer Inhalt, Formularfelder und Links bleiben unverändert."""
    doc.scrub(attached_files=True, clean_pages=False, embedded_files=True, hidden_text=False,
              javascript=True, metadata=True, redactions=False, remove_links=False, reset_fields=False,
              reset_responses=True, thumbnails=True, xml_metadata=True)


def search_areas(doc: fitz.Document, query: str, cache: dict[int, core.PageText] | None = None,
                 padding: float = SEARCH_PADDING) -> list[tuple[int, fitz.Rect]]:
    """Alle Fundstellen von `query` als zu schwärzende Flächen [(Seite, Rechteck)]."""
    out: list[tuple[int, fitz.Rect]] = []
    for hit in core.search_text(doc, query, cache):
        for r in hit.rects:
            out.append((hit.page, fitz.Rect(r) + (-padding, -padding, padding, padding)))
    return out


def text_areas(pt: core.PageText, page_index: int, start: int, end: int,
               padding: float = SEARCH_PADDING) -> list[tuple[int, fitz.Rect]]:
    """Flächen für die Zeichen [start, end) einer Seite (z. B. markierter Text)."""
    return [(page_index, fitz.Rect(r) + (-padding, -padding, padding, padding))
            for r in core.line_rects(pt, start, end)]
