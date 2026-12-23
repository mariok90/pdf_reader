"""Seitenanzeige (fortlaufend, mit Zoom), verschiebbare Unterschrift, Formularfelder,
frei platzierbarer Text und Symbole."""
from __future__ import annotations

import pymupdf as fitz
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsProxyWidget,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QLineEdit,
    QPlainTextEdit,
    QToolTip,
)

from . import core

PAGE_GAP = 14
MIN_ZOOM, MAX_ZOOM = 0.1, 8.0


def render_page(page: fitz.Page, scale: float) -> QImage:
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
    return img.copy()  # Daten von PyMuPDF lösen


class _ResizeHandle(QGraphicsRectItem):
    """Kleines Quadrat unten rechts, mit dem die Unterschrift skaliert wird."""

    SIZE = 12

    def __init__(self, parent: QGraphicsItem):
        s = self.SIZE
        super().__init__(-s / 2, -s / 2, s, s, parent)
        self.setBrush(QBrush(QColor("#1a73e8")))
        self.setPen(QPen(Qt.GlobalColor.white, 1.5))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor))
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)

    def mousePressEvent(self, event):
        event.accept()

    def mouseMoveEvent(self, event):
        self.parentItem().handle_dragged(event.scenePos())
        event.accept()


class SignatureItem(QGraphicsPixmapItem):
    """Bild der Unterschrift, das man verschieben und über die Ecke in der Größe ändern kann.

    Die Breite wird in PDF-Punkten gespeichert, damit sie beim Zoomen erhalten bleibt.
    """

    kind = "signature"

    def __init__(self, image_bytes: bytes, width_pt: float = 160, zoom: float = 1.0):
        img = QImage.fromData(image_bytes)
        super().__init__(QPixmap.fromImage(img))
        self.image_bytes = image_bytes
        self.width_pt = width_pt
        self.zoom = zoom
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        )
        self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        # Ganze Box anklickbar, auch dort, wo das Bild transparent ist (weißer Hintergrund entfernt)
        self.setShapeMode(QGraphicsPixmapItem.ShapeMode.BoundingRectShape)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.setZValue(100)
        self.handle = _ResizeHandle(self)
        self.handle.setVisible(False)
        self._apply()

    def aspect(self) -> float:
        return self.pixmap().height() / max(1, self.pixmap().width())

    def set_image(self, image_bytes: bytes) -> None:
        self.image_bytes = image_bytes
        self.setPixmap(QPixmap.fromImage(QImage.fromData(image_bytes)))
        self._apply()

    def _apply(self) -> None:
        self.setScale(self.width_pt * self.zoom / max(1, self.pixmap().width()))
        self.handle.setPos(self.pixmap().width(), self.pixmap().height())

    def set_zoom(self, zoom: float) -> None:
        self.zoom = zoom
        self._apply()

    def set_width_pt(self, width_pt: float) -> None:
        self.width_pt = max(10.0, width_pt)
        self._apply()

    def handle_dragged(self, scene_pos: QPointF) -> None:
        self.set_width_pt((scene_pos.x() - self.scenePos().x()) / self.zoom)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.handle.setVisible(bool(value))
        return super().itemChange(change, value)

    def paint(self, painter: QPainter, option, widget=None):
        super().paint(painter, option, widget)
        if self.isSelected():
            painter.setPen(_dashed_pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())


def _dashed_pen() -> QPen:
    pen = QPen(QColor("#1a73e8"))
    pen.setStyle(Qt.PenStyle.DashLine)
    pen.setCosmetic(True)
    return pen


class SymbolItem(QGraphicsItem):
    """Haken, Kreuz, Punkt oder Kreis – verschiebbar und über die Ecke größenveränderbar.

    Lokale Koordinaten sind Bildschirm-Pixel; die Größe wird in PDF-Punkten gespeichert.
    """

    def __init__(self, kind: str, size_pt: tuple[float, float], color: QColor, zoom: float):
        super().__init__()
        self.kind = kind
        self.w_pt, self.h_pt = size_pt
        self.color = QColor(color)
        self.zoom = zoom
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.setZValue(90)
        self.handle = _ResizeHandle(self)
        self.handle.setVisible(False)
        self._update_handle()
        self.setToolTip(core.SYMBOLS.get(kind, kind))

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.w_pt * self.zoom, self.h_pt * self.zoom)

    def set_zoom(self, zoom: float) -> None:
        self.prepareGeometryChange()
        self.zoom = zoom
        self._update_handle()

    def set_size_pt(self, w: float, h: float) -> None:
        self.prepareGeometryChange()
        self.w_pt, self.h_pt = max(4.0, w), max(4.0, h)
        self._update_handle()
        self.update()

    def _update_handle(self) -> None:
        self.handle.setPos(self.w_pt * self.zoom, self.h_pt * self.zoom)

    def handle_dragged(self, scene_pos: QPointF) -> None:
        d = scene_pos - self.scenePos()
        w, h = d.x() / self.zoom, d.y() / self.zoom
        if self.kind != "circle":  # nur der Kreis darf oval werden
            w = h = max(w, h)
        self.set_size_pt(w, h)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.handle.setVisible(bool(value))
        return super().itemChange(change, value)

    def paint(self, painter: QPainter, option, widget=None):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.zoom, self.zoom)
        for st in core.symbol_strokes(self.kind, fitz.Rect(0, 0, self.w_pt, self.h_pt)):
            if st.width:
                pen = QPen(self.color, st.width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(self.color)
            if st.ellipse:
                (x0, y0), (x1, y1) = st.points
                painter.drawEllipse(QRectF(x0, y0, x1 - x0, y1 - y0))
            else:
                path = QPainterPath(QPointF(*st.points[0]))
                for pt in st.points[1:]:
                    path.lineTo(QPointF(*pt))
                painter.drawPath(path)
        painter.restore()
        if self.isSelected():
            painter.setPen(_dashed_pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())


class TextBoxItem(QGraphicsTextItem):
    """Frei platzierbarer Text. Doppelklick bearbeitet, Ziehen verschiebt.

    Lokale Koordinaten sind PDF-Punkte; die Zoomstufe wird über setScale umgesetzt,
    damit die Vorschau genau der späteren PDF entspricht.
    """

    FONT_FAMILY = "Arial"

    def __init__(self, view: "PdfView", font_size: float, color: QColor, zoom: float):
        super().__init__()
        self._view = view
        self.font_size = font_size
        font = QFont(self.FONT_FAMILY)
        font.setStyleHint(QFont.StyleHint.SansSerif)
        font.setPixelSize(max(1, round(font_size)))
        self.setFont(font)
        self.setDefaultTextColor(QColor(color))
        self.document().setDocumentMargin(0)
        opt = self.document().defaultTextOption()
        opt.setWrapMode(QTextOption.WrapMode.NoWrap)
        self.document().setDefaultTextOption(opt)
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable
                      | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
                      | QGraphicsItem.GraphicsItemFlag.ItemIsFocusable)
        self.setScale(zoom)
        self.setZValue(90)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.setToolTip("Doppelklick zum Bearbeiten, Ziehen zum Verschieben")

    @property
    def color(self) -> QColor:
        return self.defaultTextColor()

    def set_zoom(self, zoom: float) -> None:
        self.setScale(zoom)

    def set_font_size(self, size: float) -> None:
        self.font_size = size
        f = self.font()
        f.setPixelSize(max(1, round(size)))
        self.setFont(f)

    def metrics(self) -> tuple[float, float]:
        """(Grundlinie der 1. Zeile, Zeilenabstand) als Anteil der Schriftgröße."""
        self.document().documentLayout()  # Layout erzwingen
        block = self.document().firstBlock()
        layout = block.layout()
        if layout is None or layout.lineCount() == 0:
            return core.TEXT_ASCENT, core.TEXT_LINE_HEIGHT
        line = layout.lineAt(0)
        size = max(1, round(self.font_size))
        return line.ascent() / size, line.height() / size

    def is_editing(self) -> bool:
        return self.textInteractionFlags() != Qt.TextInteractionFlag.NoTextInteraction

    def start_editing(self) -> None:
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setCursor(QCursor(Qt.CursorShape.IBeamCursor))
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        self.setTextCursor(cur)

    def stop_editing(self) -> None:
        if not self.is_editing():
            return
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        cur = self.textCursor()
        cur.clearSelection()
        self.setTextCursor(cur)
        if not self.toPlainText().strip():
            QTimer.singleShot(0, lambda: self._view.remove_overlay(self))

    def mouseDoubleClickEvent(self, event):
        if not self.is_editing():
            self.start_editing()
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.clearFocus()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self.stop_editing()

    def boundingRect(self) -> QRectF:
        r = super().boundingRect()
        if r.width() < self.font_size * 0.6:  # leerer Text: Platz für den Cursor lassen
            r.setWidth(self.font_size * 0.6)
        return r

    def paint(self, painter: QPainter, option, widget=None):
        super().paint(painter, option, widget)
        if self.isSelected() or self.is_editing():
            painter.setPen(_dashed_pen())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())


class FieldItem(QGraphicsRectItem):
    """Halbtransparente Markierung über einem Formularfeld; ein Klick startet die Bearbeitung."""

    FILL = QColor(26, 115, 232, 28)
    FILL_HOVER = QColor(26, 115, 232, 60)

    def __init__(self, view: "PdfView", index: int, f: core.FormField, rect: QRectF):
        super().__init__(rect)
        self._view = view
        self.index = index
        self.field = f
        self.setPen(QPen(Qt.PenStyle.NoPen))
        self.setBrush(self.FILL)
        self.setZValue(50)
        self.setAcceptHoverEvents(True)
        text_like = f.kind in (core.FIELD_TEXT,)
        self.setCursor(QCursor(Qt.CursorShape.IBeamCursor if text_like else Qt.CursorShape.PointingHandCursor))
        if f.name:
            self.setToolTip(f.name)

    def set_highlight(self, on: bool) -> None:
        self.setBrush(self.FILL if on else Qt.BrushStyle.NoBrush)

    def hoverEnterEvent(self, event):
        self.setBrush(self.FILL_HOVER)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        self.set_highlight(self._view.highlight_fields)
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self._view.activate_field(self.index)
        else:
            super().mousePressEvent(event)


# Feld-Editoren sehen immer aus wie das Papier darunter: Schriftfarbe ausdrücklich schwarz, sonst nimmt
# Qt im dunklen Windows-Design die helle Systemschrift und der getippte Text ist auf Weiß unsichtbar.
EDITOR_STYLE = ("background: #ffffff; color: #000000; border: 2px solid #1a73e8; padding: 0px;"
                " selection-background-color: #1a73e8; selection-color: #ffffff;")


class _FieldLineEdit(QLineEdit):
    def __init__(self, view: "PdfView"):
        super().__init__()
        self._view = view

    def keyPressEvent(self, event):
        k = event.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._view.close_editor(True)
        elif k == Qt.Key.Key_Escape:
            self._view.close_editor(False)
        elif k == Qt.Key.Key_Tab:
            self._view.close_editor(True, move=1)
        elif k == Qt.Key.Key_Backtab:
            self._view.close_editor(True, move=-1)
        else:
            super().keyPressEvent(event)

    def focusNextPrevChild(self, nxt):  # Tab selbst behandeln
        return False

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            QTimer.singleShot(0, lambda: self._view.close_editor(True, editor=self))


class _FieldTextEdit(QPlainTextEdit):
    def __init__(self, view: "PdfView"):
        super().__init__()
        self._view = view
        self.setTabChangesFocus(False)

    def text(self) -> str:
        return self.toPlainText()

    def keyPressEvent(self, event):
        k = event.key()
        ctrl = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ctrl:
            self._view.close_editor(True)
        elif k == Qt.Key.Key_Escape:
            self._view.close_editor(False)
        elif k == Qt.Key.Key_Tab:
            self._view.close_editor(True, move=1)
        elif k == Qt.Key.Key_Backtab:
            self._view.close_editor(True, move=-1)
        else:
            super().keyPressEvent(event)

    def focusNextPrevChild(self, nxt):
        return False

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            QTimer.singleShot(0, lambda: self._view.close_editor(True, editor=self))


class _FieldCombo(QComboBox):
    def __init__(self, view: "PdfView"):
        super().__init__()
        self._view = view

    def text(self) -> str:
        return self.currentText()

    def keyPressEvent(self, event):
        k = event.key()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._view.close_editor(True)
        elif k == Qt.Key.Key_Escape:
            self._view.close_editor(False)
        elif k == Qt.Key.Key_Tab:
            self._view.close_editor(True, move=1)
        else:
            super().keyPressEvent(event)

    def hidePopup(self):
        super().hidePopup()
        if not self.isEditable():
            QTimer.singleShot(0, lambda: self._view.close_editor(True, editor=self))


class PdfView(QGraphicsView):
    currentPageChanged = Signal(int)
    zoomChanged = Signal(float)
    filesDropped = Signal(list)
    fieldChanged = Signal(int, int, object)  # Seite, xref, neuer Wert
    signatureFieldClicked = Signal(int, object)  # Seite, fitz.Rect
    toolChanged = Signal(object)  # None oder Werkzeugname
    overlaysChanged = Signal(int)  # Anzahl noch nicht fest eingefügter Elemente
    finishRequested = Signal()  # Enter: alles fest übernehmen
    selectionChanged = Signal(bool)  # Text markiert ja/nein
    markupRequested = Signal(str)  # Markier-Werkzeug: markierten Text hervorheben/unter-/durchstreichen
    noteRequested = Signal(int, object)  # Seite, fitz.Point: Notiz setzen
    inkDrawn = Signal(int, list)  # Seite, Punkte (PDF-Punkte der angezeigten Seite)
    commentAction = Signal(str, object, object)  # "edit"/"delete"/"color", core.Comment, Farbe (hex)
    commentSelected = Signal(object)  # core.Comment oder None

    TOOLS = ("text", *core.SYMBOLS, "signature")  # Ausfüllen (schwebende Elemente)
    COMMENT_TOOLS = tuple(core.COMMENT_KINDS)  # Kommentieren (echte PDF-Anmerkungen)
    MARKUP_TOOLS = ("highlight", "underline", "strikeout")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#5f6368"))
        self.page_border = QColor("#3c4043")
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setAcceptDrops(True)

        self.doc: fitz.Document | None = None
        self.zoom = 1.0
        self._layout_zoom = 1.0
        self._bg_items: list[QGraphicsRectItem] = []
        self._pix_items: list[QGraphicsPixmapItem] = []
        self._rendered: list[float] = []  # Zoom, mit dem die Seite zuletzt gerendert wurde (0 = nicht)
        self._current = 0

        # Formularfelder
        self.fields: list[core.FormField] = []
        self._field_items: list[FieldItem] = []
        self.highlight_fields = True
        self._editor_proxy: QGraphicsProxyWidget | None = None
        self._editor_index = -1

        # Frei platzierte Elemente (Text, Symbole), noch nicht fest in der PDF
        self.overlays: list[QGraphicsItem] = []
        self.tool: str | None = None
        self.text_size = 11.0
        self.symbol_size = 12.0
        self.fill_color = QColor("#000000")
        self.signature_bytes: bytes | None = None
        self.signature_width = 160.0
        self._ghost: QGraphicsItem | None = None  # Vorschau am Mauszeiger

        # Suchtreffer (gelb), der aktuelle orange
        self.search_hits: list[core.SearchHit] = []
        self.search_index = -1
        self._search_items: list[list[QGraphicsRectItem]] = []

        # Text markieren: (Seite, Zeichenindex) von Anfang (Anker) und Ende der Markierung
        self.text_cache: dict[int, core.PageText] = {}  # wird vom Hauptfenster geteilt
        self._sel_anchor: tuple[int, int] | None = None
        self._sel_end: tuple[int, int] | None = None
        self._sel_items: list[QGraphicsRectItem] = []
        self._selecting = False
        self._ibeam = False
        self.viewport().setMouseTracking(True)

        # Kommentare (PDF-Anmerkungen)
        self._comments: dict[int, list[core.Comment]] = {}
        self.selected_comment: core.Comment | None = None
        self._comment_sel_items: list[QGraphicsRectItem] = []
        self.comment_colors: dict[str, QColor] = {k: QColor(v) for k, v in core.COMMENT_DEFAULT_COLORS.items()}
        self.ink_width = 2.0
        self._ink: tuple[int, list[fitz.Point]] | None = None
        self._ink_item: QGraphicsPathItem | None = None
        self._hover_comment: tuple[int, int] | None = None

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(30)
        self._render_timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._render_timer.start())

    # ------------------------------------------------------------------ Dokument
    def set_document(self, doc: fitz.Document | None, keep_position: bool = False) -> None:
        page = self._current if keep_position else 0
        self.close_editor(False)
        self.clear_overlays()
        self._set_selection(None, None, redraw=False)
        self._cancel_ink()
        self._comments.clear()
        self._set_comment_selection(None, redraw=False)
        self.doc = doc
        self.fields = core.form_fields(doc) if doc is not None else []
        self._layout()
        if doc is not None:
            self.go_to_page(min(page, doc.page_count - 1))

    def refresh(self, pages: list[int] | None = None) -> None:
        """Seiten neu zeichnen (nach Änderungen am Dokument)."""
        if self.doc is None:
            return
        if pages is None:
            self._comments.clear()
        else:
            for i in pages:
                self._comments.pop(i, None)
        self._check_comment_selection()
        if pages is None or len(self._pix_items) != self.doc.page_count:
            pos = self.verticalScrollBar().value()
            self._layout()
            self.verticalScrollBar().setValue(pos)
        else:
            for i in pages:
                self._rendered[i] = 0
            self._render_visible()

    def _layout(self) -> None:
        self.close_editor(True)
        self._remove_ghost()
        ov_states = [self._scene_rect_to_page(it.sceneBoundingRect()) for it in self.overlays]
        scene = self.scene()
        for it in self.overlays:
            scene.removeItem(it)
        # Python-Verweise vor scene.clear() lösen, sonst können sie auf gelöschte Qt-Objekte zeigen
        self._field_items = []
        self._search_items = []
        self._sel_items = []
        self._comment_sel_items = []
        self._ink_item = None
        self._ink = None
        self._bg_items, self._pix_items, self._rendered = [], [], []
        scene.clear()
        if self.doc is None:
            scene.setSceneRect(QRectF())
            return
        y = PAGE_GAP
        max_w = 0.0
        for page in self.doc:
            w, h = page.rect.width * self.zoom, page.rect.height * self.zoom
            bg = scene.addRect(QRectF(-w / 2, y, w, h), QPen(self.page_border), QBrush(Qt.GlobalColor.white))
            pix = QGraphicsPixmapItem(bg)
            pix.setPos(-w / 2, y)
            pix.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            self._bg_items.append(bg)
            self._pix_items.append(pix)
            self._rendered.append(0)
            y += h + PAGE_GAP
            max_w = max(max_w, w)
        scene.setSceneRect(QRectF(-max_w / 2 - PAGE_GAP, 0, max_w + 2 * PAGE_GAP, y))
        self._layout_zoom = self.zoom
        for it, st in zip(self.overlays, ov_states):
            scene.addItem(it)
            it.set_zoom(self.zoom)
            if st:
                self._place_overlay(it, st[0], fitz.Point(st[1].x0, st[1].y0))
        self._build_field_items()
        self._draw_search()
        self._draw_selection()
        self._draw_comment_selection()
        self._render_timer.start()

    def set_colors(self, canvas: QColor, page_border: QColor) -> None:
        """Farben hinter und um die Seiten (für helles und dunkles Design)."""
        self.setBackgroundBrush(canvas)
        self.page_border = QColor(page_border)
        for bg in self._bg_items:
            bg.setPen(QPen(self.page_border))

    def page_scene_rect(self, index: int) -> QRectF:
        return self._bg_items[index].rect()

    def page_at(self, scene_pos: QPointF) -> int | None:
        for i, bg in enumerate(self._bg_items):
            if bg.rect().contains(scene_pos):
                return i
        return None

    def _visible_scene_rect(self) -> QRectF:
        return self.mapToScene(self.viewport().rect()).boundingRect()

    def _render_visible(self) -> None:
        if self.doc is None:
            return
        visible = self._visible_scene_rect()
        margin = visible.height()
        area = visible.adjusted(0, -margin, 0, margin)
        dpr = self.devicePixelRatioF()
        for i, bg in enumerate(self._bg_items):
            if bg.rect().intersects(area):
                if self._rendered[i] != self.zoom:
                    img = render_page(self.doc[i], self.zoom * dpr)
                    pm = QPixmap.fromImage(img)
                    pm.setDevicePixelRatio(dpr)
                    self._pix_items[i].setPixmap(pm)
                    self._rendered[i] = self.zoom
            elif self._rendered[i]:
                # Weit entfernte Seiten freigeben, um Speicher zu sparen
                self._pix_items[i].setPixmap(QPixmap())
                self._rendered[i] = 0

    # ------------------------------------------------------------------ Navigation
    def current_page(self) -> int:
        return self._current

    def _on_scroll(self, _value=None) -> None:
        self._render_timer.start()
        if not self._bg_items:
            return
        vis = self._visible_scene_rect()
        probe = vis.top() + vis.height() * 0.35
        cur = 0
        for i, bg in enumerate(self._bg_items):
            if bg.rect().top() - PAGE_GAP <= probe:
                cur = i
            else:
                break
        if cur != self._current:
            self._current = cur
            self.currentPageChanged.emit(cur)

    def go_to_page(self, index: int) -> None:
        if not self._bg_items:
            return
        index = max(0, min(index, len(self._bg_items) - 1))
        top = self._bg_items[index].rect().top() - PAGE_GAP / 2
        self.verticalScrollBar().setValue(int(self.mapFromScene(QPointF(0, top)).y()
                                              + self.verticalScrollBar().value()))
        self._current = index
        self.currentPageChanged.emit(index)
        self._render_timer.start()

    # ------------------------------------------------------------------ Zoom
    def set_zoom(self, zoom: float) -> None:
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        if self.doc is None or abs(zoom - self.zoom) < 1e-4:
            self.zoom = zoom
            self.zoomChanged.emit(zoom)
            return
        # Position innerhalb der aktuellen Seite merken
        vis = self._visible_scene_rect()
        page = self._current
        rect = self._bg_items[page].rect()
        rel = (vis.top() - rect.top()) / rect.height() if rect.height() else 0
        self.zoom = zoom
        self._layout()
        new_rect = self._bg_items[page].rect()
        target = new_rect.top() + rel * new_rect.height()
        self.verticalScrollBar().setValue(int(self.mapFromScene(QPointF(0, target)).y()
                                              + self.verticalScrollBar().value()))
        self.zoomChanged.emit(zoom)

    def zoom_in(self):
        self.set_zoom(self.zoom * 1.2)

    def zoom_out(self):
        self.set_zoom(self.zoom / 1.2)

    def fit_width(self):
        if self.doc is None:
            return
        w = self.doc[self._current].rect.width
        avail = self.viewport().width() - 2 * PAGE_GAP - 4
        self.set_zoom(avail / w)

    def fit_page(self):
        if self.doc is None:
            return
        r = self.doc[self._current].rect
        avail_w = self.viewport().width() - 2 * PAGE_GAP - 4
        avail_h = self.viewport().height() - 2 * PAGE_GAP - 4
        self.set_zoom(min(avail_w / r.width, avail_h / r.height))
        self.go_to_page(self._current)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                self.zoom_in()
            else:
                self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_timer.start()

    # ------------------------------------------------------------------ Drag & Drop
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if paths:
                self.filesDropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def _scene_rect_to_page(self, r: QRectF) -> tuple[int, fitz.Rect] | None:
        """Szenen-Rechteck -> (Seite, Rechteck in PDF-Punkten der angezeigten Seite)."""
        if not self._bg_items:
            return None
        page = self.page_at(r.center())
        if page is None:
            # nächstgelegene Seite nehmen
            cy = r.center().y()
            page = min(range(len(self._bg_items)),
                       key=lambda i: abs(self._bg_items[i].rect().center().y() - cy))
        tl = self.page_scene_rect(page).topLeft()
        z = self._layout_zoom  # Zoom, mit dem die Szene aufgebaut ist (kann gerade wechseln)
        return page, fitz.Rect((r.left() - tl.x()) / z, (r.top() - tl.y()) / z,
                               (r.right() - tl.x()) / z, (r.bottom() - tl.y()) / z)

    # ------------------------------------------------------------------ Formularfelder
    def _build_field_items(self) -> None:
        self._field_items = []
        if self.doc is None:
            return
        for i, f in enumerate(self.fields):
            if f.read_only or f.page >= len(self._bg_items):
                continue
            tl = self.page_scene_rect(f.page).topLeft()
            z = self.zoom
            r = QRectF(tl.x() + f.rect.x0 * z, tl.y() + f.rect.y0 * z, f.rect.width * z, f.rect.height * z)
            item = FieldItem(self, i, f, r)
            item.set_highlight(self.highlight_fields)
            self.scene().addItem(item)
            self._field_items.append(item)

    def reload_fields(self) -> None:
        """Feldwerte neu aus dem Dokument lesen (nach einer Änderung)."""
        for it in self._field_items:
            if it.scene() is not None:
                self.scene().removeItem(it)
        self.fields = core.form_fields(self.doc) if self.doc is not None else []
        if self._bg_items:
            self._build_field_items()

    def set_highlight_fields(self, on: bool) -> None:
        self.highlight_fields = on
        for it in self._field_items:
            it.set_highlight(on)

    def editable_field_indices(self) -> list[int]:
        return [it.index for it in self._field_items]

    def activate_field(self, index: int) -> None:
        """Feld bearbeiten: Text/Auswahl öffnen einen Editor, Kästchen werden umgeschaltet."""
        self.close_editor(True)
        if not (0 <= index < len(self.fields)):
            return
        f = self.fields[index]
        if f.kind in (core.FIELD_CHECKBOX, core.FIELD_RADIO):
            self.fieldChanged.emit(f.page, f.xref, not f.value)
        elif f.kind == core.FIELD_SIGNATURE:
            self.signatureFieldClicked.emit(f.page, fitz.Rect(f.rect))
        elif f.kind in (core.FIELD_TEXT, core.FIELD_COMBO, core.FIELD_LIST):
            self._open_editor(index)

    def _open_editor(self, index: int) -> None:
        f = self.fields[index]
        z = self.zoom
        tl = self.page_scene_rect(f.page).topLeft()
        rect = QRectF(tl.x() + f.rect.x0 * z, tl.y() + f.rect.y0 * z, f.rect.width * z, f.rect.height * z)
        size = f.font_size or min(12.0, max(7.0, f.rect.height * 0.62))
        font = QFont("Arial")
        font.setPixelSize(max(6, round(size * z)))
        if f.kind == core.FIELD_TEXT:
            if f.multiline:
                w = _FieldTextEdit(self)
                w.setPlainText(str(f.value))
            else:
                w = _FieldLineEdit(self)
                w.setText(str(f.value))
                if f.max_len:
                    w.setMaxLength(f.max_len)
                w.selectAll()
        else:
            w = _FieldCombo(self)
            w.addItems(f.options)
            w.setEditable(f.editable_choice)
            if f.value in f.options:
                w.setCurrentIndex(f.options.index(f.value))
            elif f.editable_choice:
                w.setEditText(str(f.value))
            else:
                w.setCurrentIndex(-1)
        w.setFont(font)
        w.setStyleSheet(EDITOR_STYLE)
        proxy = self.scene().addWidget(w)
        proxy.setZValue(200)
        proxy.setMinimumSize(0, 0)
        w.setMinimumSize(0, 0)
        proxy.setGeometry(rect)
        self._editor_proxy = proxy
        self._editor_index = index
        self.ensureVisible(rect, 40, 40)
        self.setFocus()
        proxy.setFocus()
        w.setFocus()
        if isinstance(w, _FieldCombo) and not w.isEditable():
            QTimer.singleShot(0, w.showPopup)

    def editor_widget(self):
        return self._editor_proxy.widget() if self._editor_proxy is not None else None

    def close_editor(self, commit: bool, move: int = 0, editor=None) -> None:
        """Offenen Feld-Editor schließen. move=±1 öffnet danach das nächste/vorige Feld."""
        proxy = self._editor_proxy
        if proxy is None or (editor is not None and proxy.widget() is not editor):
            return
        index = self._editor_index
        w = proxy.widget()
        value = w.text()
        self._editor_proxy = None
        self._editor_index = -1
        proxy.hide()
        # Erst nach Rückkehr in die Ereignisschleife löschen (wir sind evtl. in einem Ereignis des Widgets)
        QTimer.singleShot(0, lambda: self._dispose_proxy(proxy))
        self.setFocus()
        if commit and 0 <= index < len(self.fields):
            f = self.fields[index]
            if value != f.value:
                self.fieldChanged.emit(f.page, f.xref, value)
        if move:
            order = [i for i in self.editable_field_indices()
                     if self.fields[i].kind in (core.FIELD_TEXT, core.FIELD_COMBO, core.FIELD_LIST)]
            if order:
                pos = next((k for k, i in enumerate(order) if i >= index), len(order)) if move > 0 \
                    else next((k for k in range(len(order) - 1, -1, -1) if order[k] <= index), -1)
                if move > 0 and pos < len(order) and order[pos] == index:
                    pos += 1
                elif move < 0 and pos >= 0 and order[pos] == index:
                    pos -= 1
                nxt = order[pos % len(order)]
                QTimer.singleShot(0, lambda: self.activate_field(nxt))

    def _dispose_proxy(self, proxy: QGraphicsProxyWidget) -> None:
        if proxy.scene() is not None:
            proxy.scene().removeItem(proxy)
        proxy.deleteLater()

    # ------------------------------------------------------------------ Text & Symbole
    def set_tool(self, tool: str | None) -> None:
        if tool is not None and tool not in self.TOOLS and tool not in self.COMMENT_TOOLS:
            raise ValueError(tool)
        if tool == self.tool:
            return
        self.tool = tool
        self._remove_ghost()
        self._cancel_ink()
        self._ibeam = False
        if tool is not None:
            self._set_comment_selection(None)
        if tool in self.COMMENT_TOOLS:
            self.close_editor(True)
        cursor = {None: Qt.CursorShape.ArrowCursor, "text": Qt.CursorShape.IBeamCursor,
                  **{t: Qt.CursorShape.IBeamCursor for t in self.MARKUP_TOOLS},
                  "note": Qt.CursorShape.PointingHandCursor}.get(tool, Qt.CursorShape.CrossCursor)
        self.viewport().setCursor(cursor)
        self.toolChanged.emit(tool)

    def _place_overlay(self, item: QGraphicsItem, page: int, top_left: fitz.Point) -> None:
        tl = self.page_scene_rect(page).topLeft()
        item.setPos(tl.x() + top_left.x * self.zoom, tl.y() + top_left.y * self.zoom)

    def _make_item(self, tool: str) -> QGraphicsItem | None:
        if tool == "signature":
            if not self.signature_bytes:
                return None
            return SignatureItem(self.signature_bytes, self.signature_width, self.zoom)
        if tool == "text":
            return TextBoxItem(self, self.text_size, self.fill_color, self.zoom)
        s = self.symbol_size
        return SymbolItem(tool, (s, s), self.fill_color, self.zoom)

    @staticmethod
    def _click_offset(item: QGraphicsItem) -> fitz.Point:
        """Versatz vom Klickpunkt zur linken oberen Ecke (PDF-Punkte): Element sitzt mittig am Klick,
        Text mit der ersten Zeile auf Höhe des Klicks."""
        if isinstance(item, SignatureItem):
            return fitz.Point(-item.width_pt / 2, -item.width_pt * item.aspect() / 2)
        if isinstance(item, TextBoxItem):
            return fitz.Point(0, -item.font_size * 0.6)
        return fitz.Point(-item.w_pt / 2, -item.h_pt / 2)

    def add_overlay_at(self, page: int, point: fitz.Point, tool: str | None = None) -> QGraphicsItem | None:
        """Neues Element mit dem Werkzeug an einen Punkt (PDF-Punkte der Seite) setzen."""
        tool = tool or self.tool
        if self.doc is None or tool is None:
            return None
        item = self._make_item(tool)
        if item is None:
            return None
        self.scene().clearSelection()
        self.scene().addItem(item)
        self._place_overlay(item, page, point + self._click_offset(item))
        self.overlays.append(item)
        item.setSelected(True)
        if isinstance(item, TextBoxItem):
            self.setFocus()
            item.start_editing()
        self.overlaysChanged.emit(len(self.overlays))
        return item

    def add_signature_in(self, page: int, rect: fitz.Rect) -> QGraphicsItem | None:
        """Unterschrift in ein Rechteck (z. B. Unterschriftsfeld) einpassen."""
        if self.doc is None or not self.signature_bytes:
            return None
        item = SignatureItem(self.signature_bytes, 100, self.zoom)
        a = item.aspect()
        w = min(rect.width, rect.height / a) if a else rect.width
        item.set_width_pt(w)
        h = w * a
        self.scene().clearSelection()
        self.scene().addItem(item)
        self._place_overlay(item, page, fitz.Point(rect.x0 + (rect.width - w) / 2, rect.y0 + (rect.height - h) / 2))
        self.overlays.append(item)
        item.setSelected(True)
        self.overlaysChanged.emit(len(self.overlays))
        return item

    def set_signature_image(self, data: bytes | None) -> None:
        """Bild für das Unterschrift-Werkzeug. Bereits gesetzte Unterschriften behalten ihr Bild –
        so lassen sich beliebig viele (auch verschiedene) Unterschriften setzen."""
        self.signature_bytes = data
        self._remove_ghost()

    def replace_selected_signatures(self, data: bytes) -> int:
        """Markierten, noch verschiebbaren Unterschriften ein anderes Bild geben."""
        sel = [it for it in self.overlays if isinstance(it, SignatureItem) and it.isSelected()]
        for it in sel:
            it.set_image(data)
        return len(sel)

    # Vorschau, die dem Mauszeiger folgt
    def _remove_ghost(self) -> None:
        if self._ghost is not None:
            if self._ghost.scene() is not None:
                self._ghost.scene().removeItem(self._ghost)
            self._ghost = None

    def _update_ghost(self, scene_pos: QPointF) -> None:
        if not self.tool or self.tool == "text" or self.tool not in self.TOOLS or self.doc is None:
            self._remove_ghost()
            return
        page = self.page_at(scene_pos)
        if page is None:
            if self._ghost is not None:
                self._ghost.hide()
            return
        if self._ghost is None or getattr(self._ghost, "kind", None) != self.tool:
            self._remove_ghost()
            self._ghost = self._make_item(self.tool)
            if self._ghost is None:
                return
            self._ghost.setOpacity(0.55)
            self._ghost.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            self._ghost.setAcceptHoverEvents(False)
            self._ghost.setZValue(300)
            self.scene().addItem(self._ghost)
        offset = self._click_offset(self._ghost)
        self._ghost.setPos(scene_pos.x() + offset.x * self.zoom, scene_pos.y() + offset.y * self.zoom)
        self._ghost.show()

    def leaveEvent(self, event):
        if self._ghost is not None:
            self._ghost.hide()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        if self._ink is not None:
            self._extend_ink(self.mapToScene(event.position().toPoint()))
            event.accept()
            return
        if self.tool and not self._selecting:
            self._update_ghost(self.mapToScene(event.position().toPoint()))
        elif self._selecting:
            vp = event.position().toPoint()
            self._autoscroll(vp)
            pos = self._text_pos(self.mapToScene(vp))
            if pos is not None and pos != self._sel_end:
                self._set_selection(self._sel_anchor, pos)
                if self.has_selection() and self.selected_comment is not None:
                    self._set_comment_selection(None)  # wer zieht, will Text markieren
            event.accept()
            return
        else:
            self._update_text_cursor(event.position().toPoint())
            self._update_comment_hover(event.position().toPoint(), event.globalPosition().toPoint())
        super().mouseMoveEvent(event)

    def remove_overlay(self, item: QGraphicsItem) -> None:
        if item in self.overlays:
            self.overlays.remove(item)
            if item.scene() is not None:
                self.scene().removeItem(item)
            self.overlaysChanged.emit(len(self.overlays))

    def remove_selected_overlays(self) -> bool:
        sel = [it for it in self.overlays if it.isSelected()
               and not (isinstance(it, TextBoxItem) and it.is_editing())]
        for it in sel:
            self.remove_overlay(it)
        return bool(sel)

    def remove_last_overlay(self) -> bool:
        if not self.overlays:
            return False
        self.remove_overlay(self.overlays[-1])
        return True

    def clear_overlays(self) -> None:
        had = bool(self.overlays)
        for it in self.overlays:
            if it.scene() is not None:
                self.scene().removeItem(it)
        self.overlays = []
        if had:
            self.overlaysChanged.emit(0)

    def selected_overlays(self) -> list[QGraphicsItem]:
        return [it for it in self.overlays if it.isSelected()]

    def editing_text(self) -> bool:
        return any(isinstance(it, TextBoxItem) and it.is_editing() for it in self.overlays)

    def take_overlays(self) -> list[dict]:
        """Alle platzierten Elemente als Beschreibung zurückgeben und aus der Ansicht entfernen."""
        result = []
        for it in list(self.overlays):
            if isinstance(it, TextBoxItem):
                text = it.toPlainText()
                if not text.strip():
                    continue
                ascent, line_h = it.metrics()
                state = self._scene_rect_to_page(it.sceneBoundingRect())
                if state is None:
                    continue
                page, rect = state
                c = it.color
                result.append(dict(type="text", page=page, top_left=fitz.Point(rect.x0, rect.y0), text=text,
                                   size=it.font_size, color=(c.redF(), c.greenF(), c.blueF()),
                                   ascent=ascent, line_height=line_h))
            elif isinstance(it, SignatureItem):
                # exakte Bildfläche (sceneBoundingRect enthält einen Halbpixel-Rand)
                z = it.zoom
                state = self._scene_rect_to_page(QRectF(it.scenePos().x(), it.scenePos().y(),
                                                        it.width_pt * z, it.width_pt * it.aspect() * z))
                if state is None:
                    continue
                result.append(dict(type="image", page=state[0], rect=state[1], data=it.image_bytes))
            else:
                state = self._scene_rect_to_page(it.sceneBoundingRect())
                if state is None:
                    continue
                page, rect = state
                c = it.color
                result.append(dict(type="symbol", page=page, kind=it.kind, rect=rect,
                                   color=(c.redF(), c.greenF(), c.blueF())))
        self.clear_overlays()
        return result

    # ------------------------------------------------------------------ Suche
    SEARCH_COLOR = QColor(255, 213, 0, 90)
    SEARCH_CURRENT_COLOR = QColor(255, 120, 0, 130)

    def set_search_hits(self, hits: list[core.SearchHit], index: int = -1) -> None:
        """Treffer markieren; `index` ist der aktuelle Treffer (wird angesprungen)."""
        self.search_hits = list(hits)
        self.search_index = index if 0 <= index < len(hits) else -1
        self._draw_search()
        if self.search_index >= 0:
            self._show_hit(self.search_index)

    def set_search_index(self, index: int) -> None:
        if not self.search_hits:
            return
        self.search_index = index % len(self.search_hits)
        self._recolor_search()
        self._show_hit(self.search_index)

    def clear_search(self) -> None:
        self.set_search_hits([])

    def _hit_scene_rects(self, hit: core.SearchHit) -> list[QRectF]:
        if hit.page >= len(self._bg_items):
            return []
        tl = self.page_scene_rect(hit.page).topLeft()
        z = self.zoom
        return [QRectF(tl.x() + r.x0 * z, tl.y() + r.y0 * z, r.width * z, r.height * z).adjusted(-1, -1, 1, 1)
                for r in hit.rects]

    def _draw_search(self) -> None:
        scene = self.scene()
        for items in self._search_items:
            for it in items:
                if it.scene() is not None:
                    scene.removeItem(it)
        self._search_items = []
        if not self._bg_items:
            return
        for hit in self.search_hits:
            items = []
            for r in self._hit_scene_rects(hit):
                it = QGraphicsRectItem(r)
                it.setPen(QPen(Qt.PenStyle.NoPen))
                it.setZValue(40)  # unter Formularfeldern und eingefügten Elementen
                it.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                it.setAcceptHoverEvents(False)
                scene.addItem(it)
                items.append(it)
            self._search_items.append(items)
        self._recolor_search()

    def _recolor_search(self) -> None:
        for i, items in enumerate(self._search_items):
            color = self.SEARCH_CURRENT_COLOR if i == self.search_index else self.SEARCH_COLOR
            for it in items:
                it.setBrush(QBrush(color))

    def _show_hit(self, index: int) -> None:
        rects = self._hit_scene_rects(self.search_hits[index])
        if not rects:
            return
        r = rects[0]
        for x in rects[1:]:
            r = r.united(x)
        vis = self._visible_scene_rect()
        margin = 40 / max(self.transform().m22(), 1e-6)
        if not vis.adjusted(0, margin, 0, -margin).contains(r):
            # Treffer ins obere Drittel holen, damit man den Zusammenhang darunter sieht
            top = r.top() - vis.height() / 3
            sb = self.verticalScrollBar()
            sb.setValue(int(self.mapFromScene(QPointF(0, top)).y() + sb.value()))
        self.ensureVisible(r, 60, 20)  # waagrecht (und falls nötig senkrecht) sichtbar machen
        self._on_scroll()

    # ------------------------------------------------------------------ Text markieren
    SELECTION_COLOR = QColor(0, 120, 215, 80)

    def page_text(self, index: int) -> core.PageText:
        pt = self.text_cache.get(index)
        if pt is None:
            pt = core.page_text(self.doc[index])
            self.text_cache[index] = pt
        return pt

    def _page_point(self, scene_pos: QPointF, page: int) -> fitz.Point:
        tl = self.page_scene_rect(page).topLeft()
        return fitz.Point((scene_pos.x() - tl.x()) / self.zoom, (scene_pos.y() - tl.y()) / self.zoom)

    def _nearest_page(self, scene_pos: QPointF) -> int | None:
        if not self._bg_items:
            return None
        page = self.page_at(scene_pos)
        if page is None:
            y = scene_pos.y()
            page = min(range(len(self._bg_items)), key=lambda i: abs(self._bg_items[i].rect().center().y() - y))
        return page

    def _text_pos(self, scene_pos: QPointF, page: int | None = None) -> tuple[int, int] | None:
        """(Seite, Zeichenindex) für eine Szenenposition; zwischen Seiten an Anfang/Ende einrasten."""
        if page is None:
            page = self._nearest_page(scene_pos)
        if page is None:
            return None
        pt = self.page_text(page)
        if not pt.text:
            return (page, 0)
        rect = self.page_scene_rect(page)
        if scene_pos.y() < rect.top():
            return (page, 0)
        if scene_pos.y() > rect.bottom():
            return (page, len(pt.text))
        idx = core.char_at(pt, self._page_point(scene_pos, page))
        return (page, 0 if idx is None else idx)

    def has_selection(self) -> bool:
        return bool(self.selection_ranges())

    def selection_ranges(self) -> list[tuple[int, int, int]]:
        """[(Seite, Start, Ende)] der Markierung, in Lesereihenfolge."""
        if self._sel_anchor is None or self._sel_end is None or self.doc is None:
            return []
        a, b = sorted([self._sel_anchor, self._sel_end])
        out = []
        for page in range(a[0], b[0] + 1):
            if page >= self.doc.page_count:
                break
            n = len(self.page_text(page).text)
            start = a[1] if page == a[0] else 0
            end = b[1] if page == b[0] else n
            if end > start:
                out.append((page, start, min(end, n)))
        return out

    def selected_text(self) -> str:
        parts = [core.text_range(self.page_text(p), s, e) for p, s, e in self.selection_ranges()]
        return "\n".join(t for t in parts if t)

    def copy_selection(self) -> bool:
        text = self.selected_text()
        if not text:
            return False
        QApplication.clipboard().setText(text)
        return True

    def select_all(self) -> None:
        if self.doc is None or self.doc.page_count == 0:
            return
        last = self.doc.page_count - 1
        self._set_selection((0, 0), (last, len(self.page_text(last).text)))

    def clear_selection(self) -> None:
        self._set_selection(None, None)

    def select_word_at(self, scene_pos: QPointF) -> None:
        page = self.page_at(scene_pos)
        if page is None:
            return
        pt = self.page_text(page)
        idx = core.char_at(pt, self._page_point(scene_pos, page), snap=False)
        if idx is None:
            return
        a, b = core.word_bounds(pt, idx)
        self._set_selection((page, a), (page, b))

    def _set_selection(self, anchor, end, redraw: bool = True) -> None:
        had = self.has_selection() if self.doc is not None else False
        self._sel_anchor, self._sel_end = anchor, end
        if redraw:
            self._draw_selection()
        has = self.has_selection() if self.doc is not None else False
        if has or had:
            self.selectionChanged.emit(has)

    def _draw_selection(self) -> None:
        scene = self.scene()
        for it in self._sel_items:
            if it.scene() is not None:
                scene.removeItem(it)
        self._sel_items = []
        if not self._bg_items:
            return
        z = self.zoom
        for page, start, end in self.selection_ranges():
            if page >= len(self._bg_items):
                continue
            tl = self.page_scene_rect(page).topLeft()
            for r in core.line_rects(self.page_text(page), start, end):
                it = QGraphicsRectItem(QRectF(tl.x() + r.x0 * z, tl.y() + r.y0 * z, r.width * z, r.height * z))
                it.setPen(QPen(Qt.PenStyle.NoPen))
                it.setBrush(QBrush(self.SELECTION_COLOR))
                it.setZValue(41)
                it.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                scene.addItem(it)
                self._sel_items.append(it)

    def _blocks_selection(self, item: QGraphicsItem | None) -> bool:
        """Elemente, die selbst auf die Maus reagieren (Felder, eingefügte Elemente, Editor)."""
        while item is not None:
            if self._is_own_item(item) or isinstance(item, FieldItem):
                return True
            item = item.parentItem()
        return False

    def _update_text_cursor(self, view_pos) -> None:
        over_text = False
        if self.tool is None and self.doc is not None and not self._blocks_selection(self.itemAt(view_pos)):
            sp = self.mapToScene(view_pos)
            page = self.page_at(sp)
            if page is not None:
                c = self.comment_at(sp)
                if c is not None and c.kind not in self.MARKUP_TOOLS:
                    self._ibeam = None
                    self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                    return
                over_text = core.char_at(self.page_text(page), self._page_point(sp, page), snap=False) is not None
        if over_text != self._ibeam:
            self._ibeam = over_text
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor if over_text else Qt.CursorShape.ArrowCursor)

    def _autoscroll(self, view_pos) -> None:
        h = self.viewport().height()
        sb = self.verticalScrollBar()
        if view_pos.y() < 20:
            sb.setValue(sb.value() - 30)
        elif view_pos.y() > h - 20:
            sb.setValue(sb.value() + 30)

    def contextMenuEvent(self, event):
        if self.tool is None and self.doc is not None and not self._blocks_selection(self.itemAt(event.pos())):
            from PySide6.QtWidgets import QMenu
            c = self.comment_at(self.mapToScene(event.pos()))
            if c is not None:
                self._set_comment_selection(c)
                self.comment_menu(c).exec(event.globalPos())
                event.accept()
                return
            m = QMenu(self)
            a_copy = m.addAction("Kopieren")
            a_copy.setEnabled(self.has_selection())
            a_all = m.addAction("Alles auswählen")
            chosen = m.exec(event.globalPos())
            if chosen is a_copy:
                self.copy_selection()
            elif chosen is a_all:
                self.select_all()
            event.accept()
            return
        super().contextMenuEvent(event)

    # ------------------------------------------------------------------ Kommentare
    def page_comments(self, index: int) -> list[core.Comment]:
        items = self._comments.get(index)
        if items is None:
            items = core.page_comments(self.doc[index])
            self._comments[index] = items
        return items

    def comment_at(self, scene_pos: QPointF) -> core.Comment | None:
        if self.doc is None:
            return None
        page = self.page_at(scene_pos)
        if page is None:
            return None
        tol = max(2.0, 3.0 / self.zoom)  # ein paar Bildschirmpunkte Spielraum
        return core.comment_at(self.page_comments(page), self._page_point(scene_pos, page), tol)

    def comment_menu(self, c: core.Comment):
        """Rechtsklick-Menü für einen Kommentar."""
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        edit = "Notiz bearbeiten …" if c.kind == "note" or c.content else "Notiz hinzufügen …"
        m.addAction(edit, lambda: self.commentAction.emit("edit", c, None))
        colors = m.addMenu("Farbe")
        for name, hexcol in core.COMMENT_COLORS:
            pm = QPixmap(14, 14)
            pm.fill(QColor(hexcol))
            colors.addAction(QIcon(pm), name, lambda h=hexcol: self.commentAction.emit("color", c, h))
        if c.kind in self.MARKUP_TOOLS and c.marked_text:
            m.addAction("Markierten Text kopieren",
                        lambda: QApplication.clipboard().setText(c.marked_text))
        m.addSeparator()
        m.addAction("Kommentar löschen", lambda: self.commentAction.emit("delete", c, None))
        return m

    def _set_comment_selection(self, c: core.Comment | None, redraw: bool = True) -> None:
        old = self.selected_comment
        self.selected_comment = c
        if redraw:
            self._draw_comment_selection()
        if (old is None) != (c is None) or (old and c and (old.page, old.xref) != (c.page, c.xref)):
            self.commentSelected.emit(c)

    def select_comment(self, page: int, xref: int) -> core.Comment | None:
        """Kommentar auswählen (z. B. aus der Kommentarliste) und hinscrollen."""
        if self.doc is None or not 0 <= page < self.doc.page_count:
            return None
        c = next((x for x in self.page_comments(page) if x.xref == xref), None)
        self._set_comment_selection(c)
        if c is not None and page < len(self._bg_items):
            tl = self.page_scene_rect(page).topLeft()
            r = c.rect
            self.ensureVisible(QRectF(tl.x() + r.x0 * self.zoom, tl.y() + r.y0 * self.zoom,
                                      r.width * self.zoom, r.height * self.zoom), 60, 80)
            self._on_scroll()
        return c

    def _check_comment_selection(self) -> None:
        """Nach Änderungen: ausgewählten Kommentar neu einlesen (oder abwählen, wenn er weg ist)."""
        c = self.selected_comment
        if c is None:
            return
        fresh = None
        if self.doc is not None and c.page < self.doc.page_count:
            fresh = next((x for x in self.page_comments(c.page) if x.xref == c.xref), None)
        self._set_comment_selection(fresh)

    def _draw_comment_selection(self) -> None:
        scene = self.scene()
        for it in self._comment_sel_items:
            if it.scene() is not None:
                scene.removeItem(it)
        self._comment_sel_items = []
        c = self.selected_comment
        if c is None or c.page >= len(self._bg_items):
            return
        tl = self.page_scene_rect(c.page).topLeft()
        z = self.zoom
        pen = QPen(QColor(0, 120, 215), 1.5, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        r = c.rect
        it = QGraphicsRectItem(QRectF(tl.x() + r.x0 * z - 3, tl.y() + r.y0 * z - 3, r.width * z + 6, r.height * z + 6))
        it.setPen(pen)
        it.setZValue(45)
        it.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        scene.addItem(it)
        self._comment_sel_items.append(it)

    def _update_comment_hover(self, view_pos, global_pos) -> None:
        """Notiztext als Tooltip zeigen, wenn die Maus über einem Kommentar steht."""
        c = None
        if self.tool is None and self.doc is not None and not self._blocks_selection(self.itemAt(view_pos)):
            c = self.comment_at(self.mapToScene(view_pos))
        key = (c.page, c.xref) if c is not None else None
        if key == self._hover_comment:
            return
        self._hover_comment = key
        if c is None or not (c.content or c.kind == "note"):
            QToolTip.hideText()
            return
        head = c.label + (f" – {c.author}" if c.author else "")
        body = c.content or "(leer – Doppelklick zum Schreiben)"
        QToolTip.showText(global_pos, f"{head}\n{body}", self.viewport())

    def _comment_press(self, sp: QPointF, event) -> bool:
        page = self.page_at(sp)
        if page is None:
            return False
        self.close_editor(True)
        self.setFocus()
        if self.tool in self.MARKUP_TOOLS:
            pos = self._text_pos(sp, page)
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and self._sel_anchor is not None:
                self._set_selection(self._sel_anchor, pos)
            else:
                self._set_selection(pos, pos)
            self._selecting = True
            return True
        if self.tool == "note":
            self.noteRequested.emit(page, self._page_point(sp, page))
            return True
        if self.tool == "ink":
            self._start_ink(page, sp)
            return True
        return False

    def _start_ink(self, page: int, sp: QPointF) -> None:
        self._cancel_ink()
        self._ink = (page, [self._page_point(sp, page)])
        pen = QPen(self.comment_colors["ink"], max(1.0, self.ink_width * self.zoom))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._ink_item = QGraphicsPathItem()
        self._ink_item.setPen(pen)
        self._ink_item.setZValue(60)
        self._ink_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.scene().addItem(self._ink_item)
        self._update_ink_path()

    def _extend_ink(self, sp: QPointF) -> None:
        page, pts = self._ink
        rect = self.page_scene_rect(page)
        sp = QPointF(min(max(sp.x(), rect.left()), rect.right()), min(max(sp.y(), rect.top()), rect.bottom()))
        p = self._page_point(sp, page)
        if abs(p.x - pts[-1].x) + abs(p.y - pts[-1].y) < 0.8:
            return
        pts.append(p)
        self._update_ink_path()

    def _update_ink_path(self) -> None:
        if self._ink is None or self._ink_item is None:
            return
        page, pts = self._ink
        tl = self.page_scene_rect(page).topLeft()
        z = self.zoom
        path = QPainterPath(QPointF(tl.x() + pts[0].x * z, tl.y() + pts[0].y * z))
        for p in pts[1:]:
            path.lineTo(tl.x() + p.x * z, tl.y() + p.y * z)
        self._ink_item.setPath(path)

    def _cancel_ink(self) -> None:
        if self._ink_item is not None and self._ink_item.scene() is not None:
            self._ink_item.scene().removeItem(self._ink_item)
        self._ink_item = None
        self._ink = None

    # ------------------------------------------------------------------ Maus & Tastatur
    def _is_own_item(self, item: QGraphicsItem | None) -> bool:
        while item is not None:
            if item in self.overlays or item is self._editor_proxy:
                return True
            item = item.parentItem()
        return False

    def mousePressEvent(self, event):
        if self._ghost is not None:
            self._ghost.hide()
        if (event.button() == Qt.MouseButton.LeftButton and self.tool in self.COMMENT_TOOLS
                and self.doc is not None and not self._blocks_selection(self.itemAt(event.position().toPoint()))):
            if self._comment_press(self.mapToScene(event.position().toPoint()), event):
                event.accept()
                return
        if (event.button() == Qt.MouseButton.LeftButton and self.tool in self.TOOLS and self.doc is not None
                and not self._is_own_item(self.itemAt(event.position().toPoint()))):
            sp = self.mapToScene(event.position().toPoint())
            page = self.page_at(sp)
            if page is not None:
                self.close_editor(True)
                for it in self.overlays:
                    if isinstance(it, TextBoxItem) and it.is_editing():
                        it.clearFocus()
                tl = self.page_scene_rect(page).topLeft()
                pt = fitz.Point((sp.x() - tl.x()) / self.zoom, (sp.y() - tl.y()) / self.zoom)
                self.add_overlay_at(page, pt)  # Werkzeug bleibt aktiv: beliebig viele setzen, Esc beendet
                event.accept()
                return
        if (event.button() == Qt.MouseButton.LeftButton and self.tool is None and self.doc is not None
                and not self._blocks_selection(self.itemAt(event.position().toPoint()))):
            sp = self.mapToScene(event.position().toPoint())
            page = self.page_at(sp)
            self.close_editor(True)
            for it in self.overlays:
                if isinstance(it, TextBoxItem) and it.is_editing():
                    it.clearFocus()
            self.scene().clearSelection()
            c = self.comment_at(sp) if page is not None else None
            self._set_comment_selection(c)
            if c is not None and c.kind not in self.MARKUP_TOOLS:
                self.clear_selection()  # Notiz/Zeichnung: nur auswählen, kein Textmarkieren
                self.setFocus()
                event.accept()
                return
            if page is None:
                self.clear_selection()
            else:
                pos = self._text_pos(sp, page)
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and self._sel_anchor is not None:
                    self._set_selection(self._sel_anchor, pos)  # Umschalt+Klick erweitert
                else:
                    self._set_selection(pos, pos)
                self._selecting = True
            self.setFocus()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton and self.tool is None and self.doc is not None
                and not self._blocks_selection(self.itemAt(event.position().toPoint()))):
            c = self.comment_at(self.mapToScene(event.position().toPoint()))
            if c is not None:  # Doppelklick auf einen Kommentar: Notiztext bearbeiten
                self._selecting = False
                self.clear_selection()
                self._set_comment_selection(c)
                self.commentAction.emit("edit", c, None)
                event.accept()
                return
            self.select_word_at(self.mapToScene(event.position().toPoint()))
            self._selecting = False
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event):
        if self._ink is not None and event.button() == Qt.MouseButton.LeftButton:
            page, pts = self._ink
            self._cancel_ink()
            if len(pts) >= 2:
                self.inkDrawn.emit(page, pts)
            event.accept()
            return
        if self._selecting and event.button() == Qt.MouseButton.LeftButton:
            self._selecting = False
            if self.tool in self.MARKUP_TOOLS:
                if self.has_selection():
                    self.markupRequested.emit(self.tool)
                else:
                    self.clear_selection()
                event.accept()
                return
            if self._sel_anchor == self._sel_end:
                self.clear_selection()  # einfacher Klick ohne Ziehen hebt die Markierung auf
            event.accept()
            return
        super().mouseReleaseEvent(event)

    _EDIT_CTRL_KEYS = {Qt.Key.Key_Z, Qt.Key.Key_Y, Qt.Key.Key_A, Qt.Key.Key_C, Qt.Key.Key_V, Qt.Key.Key_X,
                       Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End,
                       Qt.Key.Key_Backspace, Qt.Key.Key_Delete}

    def event(self, event):
        # Während getippt wird, gehören Tasten wie Entf, Strg+Z, Strg+C dem Eingabefeld –
        # nicht den gleichnamigen Menü-Kürzeln (Seite löschen, Rückgängig …).
        if event.type() == QEvent.Type.ShortcutOverride and (
                self.editing_text() or self._editor_proxy is not None):
            mods = event.modifiers() & ~Qt.KeyboardModifier.ShiftModifier & ~Qt.KeyboardModifier.KeypadModifier
            if mods == Qt.KeyboardModifier.NoModifier or (
                    mods == Qt.KeyboardModifier.ControlModifier and event.key() in self._EDIT_CTRL_KEYS):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and not self.editing_text():
            if self._ink is not None:
                self._cancel_ink()
            elif self.tool:
                self.set_tool(None)
            else:
                self.scene().clearSelection()
                self.clear_selection()
                self._set_comment_selection(None)
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not self.editing_text() and self.overlays:
            self.finishRequested.emit()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and not self.editing_text():
            if self.remove_selected_overlays():
                event.accept()
                return
            if self.selected_comment is not None:
                self.commentAction.emit("delete", self.selected_comment, None)
                event.accept()
                return
        super().keyPressEvent(event)
