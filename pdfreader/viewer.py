"""Seitenanzeige (fortlaufend, mit Zoom) und das verschiebbare Unterschrift-Element."""
from __future__ import annotations

import pymupdf as fitz
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QCursor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
)

PAGE_GAP = 14
MIN_ZOOM, MAX_ZOOM = 0.1, 8.0


def render_page(page: fitz.Page, scale: float) -> QImage:
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
    return img.copy()  # Daten von PyMuPDF lösen


class _ResizeHandle(QGraphicsRectItem):
    """Kleines Quadrat unten rechts, mit dem die Unterschrift skaliert wird."""

    SIZE = 12

    def __init__(self, parent: "SignatureItem"):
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
        parent: SignatureItem = self.parentItem()
        top_left = parent.scenePos()
        new_w = max(15.0, event.scenePos().x() - top_left.x())
        parent.set_display_width(new_w)
        event.accept()


class SignatureItem(QGraphicsPixmapItem):
    """Bild der Unterschrift, das man verschieben und in der Größe ändern kann."""

    def __init__(self, image_bytes: bytes):
        img = QImage.fromData(image_bytes)
        super().__init__(QPixmap.fromImage(img))
        self.image_bytes = image_bytes
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        )
        self.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))
        self.setZValue(100)
        self.handle = _ResizeHandle(self)
        self.handle.setPos(self.pixmap().width(), self.pixmap().height())

    def set_display_width(self, width: float) -> None:
        self.setScale(width / max(1, self.pixmap().width()))

    def display_rect(self) -> QRectF:
        return self.sceneBoundingRect()

    def paint(self, painter: QPainter, option, widget=None):
        super().paint(painter, option, widget)
        pen = QPen(QColor("#1a73e8"))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.boundingRect())


class PdfView(QGraphicsView):
    currentPageChanged = Signal(int)
    zoomChanged = Signal(float)
    filesDropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setBackgroundBrush(QColor("#5f6368"))
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setAcceptDrops(True)

        self.doc: fitz.Document | None = None
        self.zoom = 1.0
        self._bg_items: list[QGraphicsRectItem] = []
        self._pix_items: list[QGraphicsPixmapItem] = []
        self._rendered: list[float] = []  # Zoom, mit dem die Seite zuletzt gerendert wurde (0 = nicht)
        self._current = 0
        self.signature: SignatureItem | None = None

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(30)
        self._render_timer.timeout.connect(self._render_visible)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self._render_timer.start())

    # ------------------------------------------------------------------ Dokument
    def set_document(self, doc: fitz.Document | None, keep_position: bool = False) -> None:
        page = self._current if keep_position else 0
        self.cancel_signature()
        self.doc = doc
        self._layout()
        if doc is not None:
            self.go_to_page(min(page, doc.page_count - 1))

    def refresh(self, pages: list[int] | None = None) -> None:
        """Seiten neu zeichnen (nach Änderungen am Dokument)."""
        if self.doc is None:
            return
        if pages is None or len(self._pix_items) != self.doc.page_count:
            pos = self.verticalScrollBar().value()
            self._layout()
            self.verticalScrollBar().setValue(pos)
        else:
            for i in pages:
                self._rendered[i] = 0
            self._render_visible()

    def _layout(self) -> None:
        sig_state = self._signature_page_rect()
        scene = self.scene()
        if self.signature is not None:
            scene.removeItem(self.signature)
        scene.clear()
        self._bg_items, self._pix_items, self._rendered = [], [], []
        if self.doc is None:
            scene.setSceneRect(QRectF())
            return
        y = PAGE_GAP
        max_w = 0.0
        for page in self.doc:
            w, h = page.rect.width * self.zoom, page.rect.height * self.zoom
            bg = scene.addRect(QRectF(-w / 2, y, w, h), QPen(QColor("#3c4043")), QBrush(Qt.GlobalColor.white))
            pix = QGraphicsPixmapItem(bg)
            pix.setPos(-w / 2, y)
            pix.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
            self._bg_items.append(bg)
            self._pix_items.append(pix)
            self._rendered.append(0)
            y += h + PAGE_GAP
            max_w = max(max_w, w)
        scene.setSceneRect(QRectF(-max_w / 2 - PAGE_GAP, 0, max_w + 2 * PAGE_GAP, y))
        if self.signature is not None:
            scene.addItem(self.signature)
            if sig_state:
                self._place_signature(*sig_state)
        self._render_timer.start()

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

    # ------------------------------------------------------------------ Unterschrift
    def start_signature(self, image_bytes: bytes, width_pt: float = 160) -> None:
        """Legt die Unterschrift mittig in den sichtbaren Bereich der aktuellen Seite."""
        self.cancel_signature()
        if self.doc is None:
            return
        self.signature = SignatureItem(image_bytes)
        self.scene().addItem(self.signature)
        page = self._current
        page_r = self.doc[page].rect
        width_pt = min(width_pt, page_r.width * 0.6)
        pm = self.signature.pixmap()
        height_pt = width_pt * pm.height() / max(1, pm.width())
        # Mittelpunkt des sichtbaren Teils der Seite in Seitenkoordinaten
        vis = self._visible_scene_rect().intersected(self.page_scene_rect(page))
        if vis.isEmpty():
            vis = self.page_scene_rect(page)
        top_left = self.page_scene_rect(page).topLeft()
        cx = (vis.center().x() - top_left.x()) / self.zoom
        cy = (vis.center().y() - top_left.y()) / self.zoom
        self._place_signature(page, fitz.Rect(cx - width_pt / 2, cy - height_pt / 2,
                                              cx + width_pt / 2, cy + height_pt / 2))
        self.signature.setSelected(True)

    def _place_signature(self, page: int, rect: fitz.Rect) -> None:
        tl = self.page_scene_rect(page).topLeft()
        self.signature.setPos(tl.x() + rect.x0 * self.zoom, tl.y() + rect.y0 * self.zoom)
        self.signature.set_display_width(rect.width * self.zoom)

    def _signature_page_rect(self) -> tuple[int, fitz.Rect] | None:
        """Seite und Rechteck (in PDF-Punkten) der aktuell platzierten Unterschrift."""
        if self.signature is None or not self._bg_items:
            return None
        r = self.signature.display_rect()
        page = self.page_at(r.center())
        if page is None:
            # nächstgelegene Seite nehmen
            cy = r.center().y()
            page = min(range(len(self._bg_items)),
                       key=lambda i: abs(self._bg_items[i].rect().center().y() - cy))
        tl = self.page_scene_rect(page).topLeft()
        z = self.zoom
        return page, fitz.Rect((r.left() - tl.x()) / z, (r.top() - tl.y()) / z,
                               (r.right() - tl.x()) / z, (r.bottom() - tl.y()) / z)

    def take_signature(self) -> tuple[int, fitz.Rect, bytes] | None:
        state = self._signature_page_rect()
        if state is None:
            return None
        data = self.signature.image_bytes
        self.cancel_signature()
        return state[0], state[1], data

    def cancel_signature(self) -> None:
        if self.signature is not None:
            if self.signature.scene() is not None:
                self.scene().removeItem(self.signature)
            self.signature = None
