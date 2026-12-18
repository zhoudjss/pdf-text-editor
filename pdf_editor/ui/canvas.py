"""Center page canvas: renders pages, draws text block hotspots and new text boxes."""
from __future__ import annotations
from ..i18n import trf

from typing import Optional

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from ..models import TextBlock, rect_tuple

MARGIN = 34


class PageCanvas(QWidget):
    blockClicked = Signal(str)
    blockDoubleClicked = Signal(str)
    emptyClicked = Signal()
    boxDrawn = Signal(object)  # pymupdf.Rect (unrotated PDF coordinates)
    addBoxInvalid = Signal()
    cursorMoved = Signal(object)  # QPointF visual coordinates (PDF points)
    zoomStepRequested = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.session = None
        self.page_index = 0
        self.zoom = 1.0
        self._pixmap: Optional[QPixmap] = None
        self._qimage: Optional[QImage] = None
        self._overlays: list[tuple[TextBlock, QRectF]] = []
        self.hovered_id: Optional[str] = None
        self.selected_id: Optional[str] = None
        self.add_mode = False
        self.show_regions = True
        self._dragging = False
        self._rubber_start: Optional[QPointF] = None
        self._rubber_end: Optional[QPointF] = None
        self._page_w = 595.0
        self._page_h = 842.0
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setMinimumSize(200, 200)

    # ---------- Loading and Refreshing ----------
    def set_document(self, session, page_index: int, zoom: float) -> None:
        self.session = session
        self.page_index = page_index
        self.zoom = zoom
        self.hovered_id = None
        self.reload()

    def set_page(self, page_index: int) -> None:
        self.page_index = page_index
        self.hovered_id = None
        self.selected_id = None
        self._dragging = False
        self._rubber_start = self._rubber_end = None
        self.reload()

    def set_zoom(self, zoom: float) -> None:
        self.zoom = max(0.2, min(5.0, float(zoom)))
        self.reload()

    def set_selected(self, block_id: Optional[str]) -> None:
        self.selected_id = block_id
        self.update()

    def set_add_mode(self, enabled: bool) -> None:
        self.add_mode = bool(enabled)
        self._dragging = False
        self._rubber_start = self._rubber_end = None
        if self.add_mode:
            self.hovered_id = None
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def reload(self) -> None:
        if self.session is None:
            return
        page = self.session.doc[self.page_index]
        self._page_w = float(page.rect.width)
        self._page_h = float(page.rect.height)
        try:
            pix = self.session.render_page(self.page_index, self.zoom)
            img = QImage(
                pix.samples,
                pix.width,
                pix.height,
                pix.stride,
                QImage.Format.Format_RGB888,
            ).copy()
            self._qimage = img
            self._pixmap = QPixmap.fromImage(img)
        except Exception:
            self._qimage = None
            self._pixmap = None
        w = int(round(self._page_w * self.zoom)) + MARGIN * 2
        h = int(round(self._page_h * self.zoom)) + MARGIN * 2
        self.setFixedSize(max(120, w), max(120, h))
        self._rebuild_overlays()
        self.update()

    def _rebuild_overlays(self) -> None:
        self._overlays = []
        if self.session is None:
            return
        page = self.session.page_info(self.page_index)
        dist = max(0.8, 0.9)  # For readability only
        for block in self.session.page_blocks(self.page_index):
            vr = self.session.visual_rect(self.page_index, block.rect)
            r = QRectF(
                MARGIN + vr.x0 * self.zoom,
                MARGIN + vr.y0 * self.zoom,
                max(4.0, vr.width * self.zoom),
                max(4.0, vr.height * self.zoom),
            )
            self._overlays.append((block, r))

    def refresh_blocks(self) -> None:
        self._rebuild_overlays()
        if self.selected_id and not any(b.id == self.selected_id for b, _ in self._overlays):
            self.selected_id = None
        self.update()

    # ---------- Coordinate Helpers ----------
    def _hit_test(self, pos: QPointF) -> Optional[TextBlock]:
        for block, rect in reversed(self._overlays):
            if rect.adjusted(-3, -3, 3, 3).contains(pos):
                return block
        return None

    def _widget_to_visual(self, pos: QPointF) -> QPointF:
        return QPointF((pos.x() - MARGIN) / self.zoom, (pos.y() - MARGIN) / self.zoom)

    def _visual_to_widget(self, x: float, y: float) -> QPointF:
        return QPointF(MARGIN + x * self.zoom, MARGIN + y * self.zoom)

    def sample_color_at_visual(self, x: float, y: float) -> tuple[int, int, int]:
        if self._qimage is None:
            return (255, 255, 255)
        px = int(x * self.zoom)
        py = int(y * self.zoom)
        if px < 0 or py < 0 or px >= self._qimage.width() or py >= self._qimage.height():
            return (255, 255, 255)
        c = self._qimage.pixelColor(px, py)
        return (c.red(), c.green(), c.blue())

    # ---------- Drawing ----------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.fillRect(self.rect(), QColor("#E9EDF4"))

        if self._pixmap is None:
            p.setPen(QColor("#8A94A6"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, trf("正在渲染页面…"))
            return

        pw, ph = self._pixmap.width(), self._pixmap.height()
        # Page shadow
        shadow = QRectF(MARGIN, MARGIN, pw, ph)
        for i, alpha in ((6, 16), (4, 22), (2, 30)):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(28, 45, 80, alpha))
            p.drawRoundedRect(shadow.translated(0, i + 1), 2, 2)
        p.drawPixmap(MARGIN, MARGIN, self._pixmap)

        # Hotspots and selection state
        for block, rect in self._overlays:
            is_selected = block.id == self.selected_id
            is_hovered = block.id == self.hovered_id
            is_scan = block.kind == "scan"
            if is_scan and self.show_regions and not is_selected and not is_hovered:
                pen = QPen(QColor(47, 107, 255, 92), 1, Qt.PenStyle.DashLine)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.setBrush(QColor(47, 107, 255, 10))
                p.drawRoundedRect(rect, 3, 3)
            if is_selected:
                pen = QPen(QColor("#F59E0B"), 2)
                p.setPen(pen)
                p.setBrush(QColor(245, 158, 11, 42))
                p.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 3, 3)
                # Small dots at the four corners to indicate selection
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#F59E0B"))
                for pt in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
                    p.drawEllipse(pt, 3, 3)
            elif is_hovered:
                pen = QPen(QColor(47, 107, 255, 230), 1.6)
                p.setPen(pen)
                p.setBrush(QColor(47, 107, 255, 42))
                p.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 3, 3)

        # Drag preview for a new text box
        if self.add_mode and self._dragging and self._rubber_start and self._rubber_end:
            r = QRectF(self._rubber_start, self._rubber_end).normalized()
            pen = QPen(QColor("#2F6BFF"), 1.8, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(47, 107, 255, 32))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor("#1D4ED8"))
            p.drawText(r.translated(8, -8), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, trf("松开鼠标创建文本框"))
        p.end()

    # ---------- Mouse Interaction ----------
    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        if self.add_mode:
            self._dragging = True
            self._rubber_start = pos
            self._rubber_end = pos
            self.update()
            return
        hit = self._hit_test(pos)
        if hit is not None:
            self.blockClicked.emit(hit.id)
        else:
            self.emptyClicked.emit()

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self.add_mode and self._dragging:
            self._rubber_end = pos
            self.update()
            return
        vis = self._widget_to_visual(pos)
        self.cursorMoved.emit(vis)
        if self.add_mode:
            return
        hit = self._hit_test(pos)
        new_hover = hit.id if hit is not None else None
        if new_hover != self.hovered_id:
            self.hovered_id = new_hover
            self.update()
        if hit is not None:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or not self.add_mode:
            return
        if not self._dragging:
            return
        self._dragging = False
        self._rubber_end = event.position()
        start, end = self._rubber_start, self._rubber_end
        self._rubber_start = self._rubber_end = None
        self.update()
        if start is None or end is None:
            return
        r = QRectF(start, end).normalized()
        if r.width() < 16 or r.height() < 12:
            self.addBoxInvalid.emit()
            return
        # widget coordinates -> visual PDF points -> unrotated PDF coordinates
        v0 = self._widget_to_visual(r.topLeft())
        v1 = self._widget_to_visual(r.bottomRight())
        v0 = QPointF(max(0.0, min(self._page_w, v0.x())), max(0.0, min(self._page_h, v0.y())))
        v1 = QPointF(max(0.0, min(self._page_w, v1.x())), max(0.0, min(self._page_h, v1.y())))
        if self.session is None:
            return
        p0 = self.session.unrotate_point(self.page_index, pymupdf.Point(v0.x(), v0.y()))
        p1 = self.session.unrotate_point(self.page_index, pymupdf.Point(v1.x(), v1.y()))
        rect = pymupdf.Rect(min(p0.x, p1.x), min(p0.y, p1.y), max(p0.x, p1.x), max(p0.y, p1.y))
        if rect.width < 6 or rect.height < 5:
            self.addBoxInvalid.emit()
            return
        self.boxDrawn.emit(rect)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self.add_mode:
            return
        hit = self._hit_test(event.position())
        if hit is not None:
            self.selected_id = hit.id
            self.blockDoubleClicked.emit(hit.id)
        event.accept()

    def leaveEvent(self, event) -> None:
        if self.hovered_id is not None and not self.add_mode:
            self.hovered_id = None
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoomStepRequested.emit(1 if delta > 0 else -1)
            event.accept()
            return
        super().wheelEvent(event)
