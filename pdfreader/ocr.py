"""Texterkennung (OCR) für gescannte Seiten, ohne Qt.

Die Seite wird als Bild gerendert, eine Texterkennung liefert Wörter mit ihrer Lage im Bild,
und diese Wörter werden als unsichtbarer Text genau über das Bild gelegt. Danach lässt sich
der Scan durchsuchen, markieren und kopieren, sieht aber unverändert aus.

Erkannt wird mit dem, was das Betriebssystem mitbringt, damit die App klein bleibt:
- Windows 10/11: Windows.Media.Ocr (die Texterkennung von Windows)
- macOS: Vision (die Texterkennung von macOS)
- sonst, oder als Ersatz: Tesseract, falls installiert (für Linux und die Tests)
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable, Sequence

import pymupdf as fitz
from PIL import Image

LANGUAGES = ("de", "en")  # bevorzugt Deutsch, Englisch als zweite Sprache
_FONT: fitz.Font | None = None


@dataclass
class OcrImage:
    """Gerenderte Seite. `png` für Vision und Tesseract, `bgra` (Rohpixel) für Windows."""
    width: int
    height: int
    png: bytes
    bgra: bytes


@dataclass
class OcrWord:
    text: str
    rect: tuple[float, float, float, float]  # Pixel im Bild, Ursprung oben links


class OcrError(Exception):
    pass


class OcrEngine:
    name = "?"
    max_pixels = 4200  # längste Bildseite
    dpi = 300

    def recognize(self, image: OcrImage) -> list[OcrWord]:  # pragma: no cover - abstrakt
        raise NotImplementedError


# ---------------------------------------------------------------- Windows
class WindowsOcr(OcrEngine):
    name = "Windows-Texterkennung"
    dpi = 300

    def __init__(self):
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine as _Engine

        engine = None
        for tag in ("de-DE", "de", "en-US", "en"):
            try:
                if _Engine.is_language_supported(Language(tag)):
                    engine = _Engine.try_create_from_language(Language(tag))
            except Exception:
                engine = None
            if engine is not None:
                break
        if engine is None:
            engine = _Engine.try_create_from_user_profile_languages()
        if engine is None:
            raise OcrError("Unter Windows ist keine Sprache für die Texterkennung installiert.")
        self._engine = engine
        self.language = engine.recognizer_language.language_tag
        try:
            self.max_pixels = int(_Engine.max_image_dimension)
        except Exception:
            self.max_pixels = 2600

    def recognize(self, image: OcrImage) -> list[OcrWord]:
        import asyncio

        from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap

        try:  # eigener Thread: COM für diesen Thread vorbereiten (schadet nicht, wenn schon geschehen)
            from winrt.runtime import ApartmentType, init_apartment
            init_apartment(ApartmentType.MULTI_THREADED)
        except Exception:
            pass
        bmp = SoftwareBitmap.create_copy_from_buffer(image.bgra, BitmapPixelFormat.BGRA8,
                                                     image.width, image.height, BitmapAlphaMode.PREMULTIPLIED)

        async def run():
            return await self._engine.recognize_async(bmp)

        result = asyncio.run(run())
        words: list[OcrWord] = []
        for line in result.lines:
            for w in line.words:
                r = w.bounding_rect
                words.append(OcrWord(w.text, (r.x, r.y, r.x + r.width, r.y + r.height)))
        return words


# ---------------------------------------------------------------- macOS
class MacVisionOcr(OcrEngine):
    name = "macOS-Texterkennung"
    dpi = 300

    def __init__(self):
        import Vision  # noqa: F401  (pyobjc-framework-Vision)
        self._vision = Vision
        req = Vision.VNRecognizeTextRequest.alloc().init()
        langs = ["de-DE", "en-US"]
        try:
            supported, _err = req.supportedRecognitionLanguagesAndReturnError_(None)
            supported = [str(s) for s in (supported or [])]
            if supported:
                langs = [l for l in langs if l in supported] or supported[:1]
        except Exception:
            pass
        self.languages = langs
        self.language = langs[0] if langs else ""

    def recognize(self, image: OcrImage) -> list[OcrWord]:
        import objc
        from Foundation import NSData

        V = self._vision
        with objc.autorelease_pool():
            data = NSData.dataWithBytes_length_(image.png, len(image.png))
            handler = V.VNImageRequestHandler.alloc().initWithData_options_(data, None)
            req = V.VNRecognizeTextRequest.alloc().init()
            req.setRecognitionLevel_(V.VNRequestTextRecognitionLevelAccurate)
            req.setUsesLanguageCorrection_(True)
            if self.languages:
                req.setRecognitionLanguages_(self.languages)
            ok, err = handler.performRequests_error_([req], None)
            if not ok:
                raise OcrError(f"macOS-Texterkennung fehlgeschlagen: {err}")
            W, H = image.width, image.height
            words: list[OcrWord] = []
            for obs in req.results() or []:
                cands = obs.topCandidates_(1)
                if not cands:
                    continue
                cand = cands[0]
                text = str(cand.string())
                line_box = obs.boundingBox()
                for start, word in _split_words(text):
                    rect = None
                    try:
                        # Bereich in UTF-16-Einheiten (wie NSString zählt)
                        loc = len(text[:start].encode("utf-16-le")) // 2
                        length = len(word.encode("utf-16-le")) // 2
                        box_obs, _e = cand.boundingBoxForRange_error_((loc, length), None)
                        if box_obs is not None:
                            rect = box_obs.boundingBox()
                    except Exception:
                        rect = None
                    if rect is None:  # Ersatz: anteilig aus der Zeile
                        rect = _proportional(line_box, text, start, word)
                    (x, y), (w, h) = rect.origin, rect.size  # normiert, Ursprung unten links
                    words.append(OcrWord(word, (x * W, (1 - y - h) * H, (x + w) * W, (1 - y) * H)))
            return words


class _NormRect:
    def __init__(self, x, y, w, h):
        self.origin = (x, y)
        self.size = (w, h)


def _proportional(line_box, text: str, start: int, word: str) -> _NormRect:
    (x, y), (w, h) = line_box.origin, line_box.size
    n = max(len(text), 1)
    return _NormRect(x + w * start / n, y, w * len(word) / n, h)


def _split_words(text: str) -> list[tuple[int, str]]:
    out, i = [], 0
    for part in text.split():
        i = text.index(part, i)
        out.append((i, part))
        i += len(part)
    return out


# ---------------------------------------------------------------- Tesseract
def _tesseract_path() -> str | None:
    found = shutil.which("tesseract")
    if found:
        return found
    for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe", "/opt/homebrew/bin/tesseract",
              "/usr/local/bin/tesseract"):
        if os.path.exists(p):
            return p
    return None


class TesseractOcr(OcrEngine):
    name = "Tesseract"
    dpi = 300

    def __init__(self):
        exe = _tesseract_path()
        if not exe:
            raise OcrError("Tesseract ist nicht installiert.")
        self.exe = exe
        try:
            out = subprocess.run([exe, "--list-langs"], capture_output=True, text=True, timeout=30,
                                 **_no_window()).stdout
            have = {l.strip() for l in out.splitlines()[1:]}
        except Exception as e:
            raise OcrError(f"Tesseract lässt sich nicht starten: {e}") from e
        langs = [l for l in ("deu", "eng") if l in have]
        self.language = "+".join(langs) or "eng"

    def recognize(self, image: OcrImage) -> list[OcrWord]:
        proc = subprocess.run([self.exe, "stdin", "stdout", "-l", self.language, "--psm", "3",
                               "--dpi", str(self.dpi), "tsv"], input=image.png, capture_output=True,
                              timeout=600, **_no_window())
        if proc.returncode != 0:
            raise OcrError(proc.stderr.decode("utf-8", "replace").strip() or "Tesseract fehlgeschlagen")
        words = []
        for row in proc.stdout.decode("utf-8", "replace").splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12 or cols[0] != "5":
                continue
            text = cols[11].strip()
            try:
                conf = float(cols[10])
            except ValueError:
                conf = 0
            if not text or conf < 0:
                continue
            x, y, w, h = (int(c) for c in cols[6:10])
            words.append(OcrWord(text, (x, y, x + w, y + h)))
        return words


def _no_window() -> dict:
    if sys.platform == "win32":
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


# ---------------------------------------------------------------- Auswahl
_ENGINE: OcrEngine | None = None
_ENGINE_ERROR: str | None = None


def engine(refresh: bool = False) -> OcrEngine | None:
    """Die beste verfügbare Texterkennung, oder None (Grund in `engine_error()`)."""
    global _ENGINE, _ENGINE_ERROR
    if _ENGINE is not None and not refresh:
        return _ENGINE
    candidates: list[type[OcrEngine]] = []
    if sys.platform == "win32":
        candidates.append(WindowsOcr)
    elif sys.platform == "darwin":
        candidates.append(MacVisionOcr)
    candidates.append(TesseractOcr)
    errors = []
    for cls in candidates:
        try:
            _ENGINE = cls()
            _ENGINE_ERROR = None
            return _ENGINE
        except Exception as e:  # Paket fehlt, Sprache fehlt …
            errors.append(f"{cls.name}: {e}")
    _ENGINE = None
    _ENGINE_ERROR = "\n".join(errors)
    return None


def engine_error() -> str:
    return _ENGINE_ERROR or ""


# ---------------------------------------------------------------- Seiten
def page_has_text(page: fitz.Page, min_chars: int = 20) -> bool:
    """Ob die Seite schon echten Text hat (dann ist sie kein reiner Scan)."""
    return len("".join(page.get_text("text", flags=fitz.TEXT_MEDIABOX_CLIP).split())) >= min_chars


def looks_scanned(doc: fitz.Document, sample: int = 3) -> bool:
    """Ob das Dokument aussieht wie ein Scan: die ersten Seiten haben Bilder, aber keinen Text."""
    pages = [doc[i] for i in range(min(sample, doc.page_count))]
    return bool(pages) and all(not page_has_text(p, 1) and p.get_images(full=False) for p in pages)


def render_page(page: fitz.Page, dpi: int = 300, max_pixels: int = 4200) -> tuple[OcrImage, float]:
    """Seite so rendern, wie sie angezeigt wird (gedreht). Gibt Bild und Pixel je Punkt zurück."""
    r = page.rect
    zoom = min(dpi / 72, max_pixels / max(r.width, r.height, 1))
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False, colorspace=fitz.csRGB)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    buf = io.BytesIO()
    img.save(buf, "PNG", compress_level=1)
    bgra = img.convert("RGBA").tobytes("raw", "BGRA")
    return OcrImage(pix.width, pix.height, buf.getvalue(), bgra), pix.width / r.width


def _font() -> fitz.Font:
    global _FONT
    if _FONT is None:
        _FONT = fitz.Font("helv")
    return _FONT


FONT_NAME = "PDFReaderOCR"


def add_text_layer(page: fitz.Page, words: Sequence[OcrWord], scale: float) -> int:
    """Wörter als unsichtbaren Text auf die Seite legen. `scale`: Bildpixel je PDF-Punkt.

    Jedes Wort wird so gestreckt, dass es genau seinen Kasten im Bild füllt; so stimmen
    Markieren und Suchtreffer mit dem sichtbaren Scan überein. Gibt die Zahl der Wörter zurück."""
    font = _font()
    asc, desc = font.ascender, font.descender
    rotation = page.rotation
    derot = page.derotation_matrix
    clip = page.rect
    shape = None
    count = 0
    for w in words:
        text = " ".join(w.text.split())
        if not text:
            continue
        box = fitz.Rect(*(v / scale for v in w.rect)) & clip
        if box.is_empty or box.width < 0.5 or box.height < 0.5:
            continue
        fs = box.height / (asc - desc)
        length = font.text_length(text, fs)
        if length <= 0:
            continue
        sx = box.width / length
        if shape is None:
            page.insert_font(fontname=FONT_NAME, fontbuffer=font.buffer)  # Unicode-Schrift, einmal je Datei
            shape = page.new_shape()
        base = fitz.Point(box.x0, box.y1 + desc * fs) * derot  # Grundlinie, Koordinaten der ungedrehten Seite
        # in Leserichtung strecken; auf quer gedrehten Seiten ist das die senkrechte Achse der Seite
        stretch = fitz.Matrix(sx, 1) if rotation in (0, 180) else fitz.Matrix(1, sx)
        shape.insert_text(base, text, fontname=FONT_NAME, fontsize=fs, rotate=rotation,
                          morph=(base, stretch), render_mode=3)
        count += 1
    if shape is not None:
        shape.commit()
    return count


@dataclass
class OcrResult:
    pages_done: list[int]
    pages_skipped: list[int]  # hatten schon Text
    words: int


def recognize_pages(doc: fitz.Document, pages: Sequence[int], eng: OcrEngine, skip_text_pages: bool = True,
                    progress: Callable[[int, int, int], bool] | None = None,
                    run: Callable[[Callable[[], list[OcrWord]]], list[OcrWord]] | None = None) -> OcrResult:
    """Texterkennung für die angegebenen Seiten, ändert `doc`.

    progress(nr, gesamt, seite) wird vor jeder Seite aufgerufen; gibt es False zurück, wird abgebrochen.
    run(funktion) darf die eigentliche Erkennung z. B. in einem Hintergrund-Thread ausführen."""
    done, skipped, total_words = [], [], 0
    for n, i in enumerate(pages):
        if progress is not None and progress(n, len(pages), i) is False:
            break
        page = doc[i]
        if skip_text_pages and page_has_text(page):
            skipped.append(i)
            continue
        image, scale = render_page(page, eng.dpi, eng.max_pixels)
        words = run(lambda: eng.recognize(image)) if run else eng.recognize(image)
        total_words += add_text_layer(page, words, scale)
        done.append(i)
    return OcrResult(done, skipped, total_words)


def _log(*parts) -> None:
    """Ausgabe des Selbsttests; die Windows-EXE hat keine Konsole, daher auch in eine Datei."""
    line = " ".join(str(p) for p in parts)
    print(line)
    path = os.environ.get("PDFREADER_SELFTEST_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def selftest() -> int:
    """Für den automatischen Build-Test: erkennt die Texterkennung in der fertigen App Text?"""
    eng = engine()
    if eng is None:
        _log("ocr selftest: keine Texterkennung:", engine_error())
        return 1
    doc = fitz.open()
    page = doc.new_page(width=420, height=200)
    page.insert_text((30, 90), "Hallo Welt Prüfung", fontsize=28)
    image, scale = render_page(page, eng.dpi, eng.max_pixels)
    try:
        words = eng.recognize(image)
    except Exception as e:
        _log("ocr selftest: Fehler:", repr(e))
        return 1
    text = " ".join(w.text for w in words)
    _log(f"ocr selftest: {eng.name} ({getattr(eng, 'language', '')}): {text!r}")
    return 0 if "Welt" in text else 1
