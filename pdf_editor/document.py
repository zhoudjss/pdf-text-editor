"""Document session: page analysis, edit history, preview rebuild, and export."""
from __future__ import annotations

import os
import traceback
from typing import Optional

import numpy as np
import pymupdf

from .digital import apply_digital_op, extract_digital_blocks
from .fonts import FontCatalog, get_catalog
from .models import EditOp, PageInfo, TextBlock, new_op_id, rect_tuple
from .scan import apply_scan_op


class PdfOpenError(Exception):
    pass


class PdfPasswordError(PdfOpenError):
    pass


def _image_coverage(page: pymupdf.Page) -> float:
    try:
        prect = page.rect
        area = max(1.0, float(prect.width * prect.height))
        best = 0.0
        for info in page.get_image_info():
            bbox = info.get("bbox")
            if not bbox:
                continue
            w = max(0.0, float(bbox[2]) - float(bbox[0]))
            h = max(0.0, float(bbox[3]) - float(bbox[1]))
            best = max(best, (w * h) / area)
        return min(1.0, best)
    except Exception:
        return 0.0


def _visible_char_count(page: pymupdf.Page) -> int:
    """Count visible text characters; hidden OCR layers (render mode 3 / opacity 0) are not counted."""
    try:
        trace = page.get_texttrace()
    except Exception:
        return 0
    count = 0
    for span in trace:
        try:
            stype = int(span.get("type", 0))
            opacity = float(span.get("opacity", 1.0))
        except Exception:
            stype, opacity = 0, 1.0
        if stype == 3 or opacity <= 0.01:
            continue
        chars = span.get("chars") or []
        for ch in chars:
            # get_texttrace chars: (unicode, glyph_id, origin, bbox)
            try:
                u = ch[0]
                if isinstance(u, int):
                    u = chr(u)
                if u and str(u).strip():
                    count += 1
            except Exception:
                continue
    return count


def detect_page_kind(page: pymupdf.Page, digital_blocks: list[TextBlock]) -> str:
    """Determine whether a page is a digital text page or a scanned image page."""
    coverage = _image_coverage(page)
    if coverage >= 0.55:
        vis = _visible_char_count(page)
        txt_chars = sum(len("".join(b.text.split())) for b in digital_blocks)
        # Full-page image + almost no visible text (possibly with a hidden OCR layer) => scanned page
        if vis < 30 or (vis < 120 and txt_chars > 0 and coverage >= 0.85 and vis * 3 < txt_chars):
            return "scan"
    return "digital"


class DocumentSession:
    def __init__(self, path: str, password: str = "") -> None:
        self.path = os.path.abspath(path)
        self.password = password or ""
        self.catalog: FontCatalog = get_catalog()
        try:
            with open(self.path, "rb") as fh:
                self.src_bytes = fh.read()
        except OSError as exc:
            raise PdfOpenError(f"Failed to read file: {exc}") from exc
        try:
            src = self._open_source()
        except PdfPasswordError:
            raise
        except Exception as exc:
            raise PdfOpenError(f"Failed to open PDF: {exc}") from exc

        self.page_infos: list[PageInfo] = []
        self.blocks_by_page: dict[int, list[TextBlock]] = {}
        self.block_index: dict[str, TextBlock] = {}
        self.ops: list[EditOp] = []
        self._history: list[list[EditOp]] = [[]]
        self._hist_index = 0
        self.apply_errors: list[str] = []
        self.doc: pymupdf.Document = src
        # Original page geometry matrix (rotated pages in the working copy are "unrotated" when modified, so this must be saved separately)
        self._rotation_matrices: list[pymupdf.Matrix] = []
        self._derotation_matrices: list[pymupdf.Matrix] = []

        for i in range(src.page_count):
            page = src[i]
            self._rotation_matrices.append(pymupdf.Matrix(page.rotation_matrix))
            self._derotation_matrices.append(pymupdf.Matrix(page.derotation_matrix))
            blocks = extract_digital_blocks(src, i)
            kind = detect_page_kind(page, blocks)
            info = PageInfo(
                index=i,
                width=float(page.rect.width),
                height=float(page.rect.height),
                rotation=int(page.rotation or 0),
                kind=kind,
                label="Scanned image page" if kind == "scan" else "Digital text page",
                ocr_loaded=False,
                blocks=blocks if kind == "digital" else [],
            )
            self.page_infos.append(info)
            self.blocks_by_page[i] = info.blocks
            for b in info.blocks:
                self.block_index[b.id] = b
        self._rebuild()

    # ---------- Basic Open/Rebuild ----------
    def _open_source(self) -> pymupdf.Document:
        doc = pymupdf.open(stream=self.src_bytes, filetype="pdf")
        if doc.needs_pass:
            if not doc.authenticate(self.password):
                doc.close()
                raise PdfPasswordError("The PDF is encrypted and requires a password.")
        return doc

    @property
    def page_count(self) -> int:
        return len(self.page_infos)

    def page_info(self, page_index: int) -> PageInfo:
        return self.page_infos[page_index]

    def op_for_block(self, block_id: str) -> Optional[EditOp]:
        for op in reversed(self.ops):
            if op.block_id == block_id:
                return op
        return None

    def ops_for_page(self, page_index: int) -> list[EditOp]:
        return [op for op in self.ops if op.page == page_index]

    def _apply_op(self, doc: pymupdf.Document, op: EditOp) -> None:
        page = doc[op.page]
        block = self.block_index.get(op.block_id)
        if op.kind == "digital":
            apply_digital_op(page, op, self.catalog, source_block=block, doc=doc)
        else:
            apply_scan_op(page, op, self.catalog, source_block=block, doc=doc)

    def _visualize_op(self, op: EditOp, page_index: int) -> EditOp:
        """Convert operations from the "unrotated coordinate system" to the final visual page coordinate system (used for pages after deskewing)."""
        rot = int(self.page_infos[page_index].rotation or 0) % 360
        if rot == 0:
            return op
        vis = op.copy()
        vis.rect = rect_tuple(self.visual_rect(page_index, op.rect))
        if op.origin is not None:
            p = pymupdf.Point(op.origin[0], op.origin[1]) * self._rotation_matrices[page_index]
            vis.origin = (float(p.x), float(p.y))
        if op.kind == "scan":
            a = float(op.angle or 0.0) + rot
            while a <= -180:
                a += 360
            while a > 180:
                a -= 360
            vis.angle = a
        else:
            # Digital text blocks are always horizontal in the final visual page
            vis.angle = float(op.angle or 0.0) if op.is_new else 0.0
        return vis

    def _apply_all_ops(self, doc: pymupdf.Document) -> list[str]:
        errors: list[str] = []
        normalized_pages: set[int] = set()
        for op in self.ops:
            try:
                info = self.page_infos[op.page]
                if int(info.rotation or 0) % 360 != 0 and op.page not in normalized_pages:
                    # Bake page rotation into the content so subsequent operations all use the final visual coordinate system
                    try:
                        doc[op.page].remove_rotation()
                    except Exception:
                        pass
                    normalized_pages.add(op.page)
                vop = self._visualize_op(op, op.page)
                self._apply_op(doc, vop)
            except Exception as exc:
                errors.append(f"Operation failed on page {op.page + 1}: {exc}")
                traceback.print_exc()
        return errors

    def _rebuild(self) -> None:
        doc = self._open_source()
        self.apply_errors = self._apply_all_ops(doc)
        old = self.doc
        self.doc = doc
        if old is not None and old is not doc:
            try:
                old.close()
            except Exception:
                pass

    # ---------- Text Block Management ----------
    def page_blocks(self, page_index: int) -> list[TextBlock]:
        """Return all currently clickable text blocks on the page (original blocks + added text boxes)."""
        info = self.page_infos[page_index]
        blocks = list(info.blocks)
        for op in self.ops:
            if op.page == page_index and op.is_new:
                blocks.append(
                    TextBlock(
                        id=op.block_id,
                        page=page_index,
                        kind=op.kind,
                        rect=op.rect,
                        text=op.new_text,
                        font_family=op.font_family,
                        font_size=op.font_size,
                        color=op.color,
                        bold=op.bold,
                        italic=op.italic,
                        origin=op.origin,
                        angle=op.angle,
                        confidence=1.0,
                        bg_color=op.bg_color,
                    )
                )
        return blocks

    def block_by_id(self, block_id: str) -> Optional[TextBlock]:
        if block_id in self.block_index:
            return self.block_index[block_id]
        for op in self.ops:
            if op.block_id == block_id and op.is_new:
                return TextBlock(
                    id=op.block_id,
                    page=op.page,
                    kind=op.kind,
                    rect=op.rect,
                    text="",
                    font_family=op.font_family,
                    font_size=op.font_size,
                    color=op.color,
                    bold=op.bold,
                    italic=op.italic,
                    angle=op.angle,
                    bg_color=op.bg_color,
                )
        return None

    def set_ocr_blocks(self, page_index: int, blocks: list[TextBlock]) -> None:
        info = self.page_infos[page_index]
        for b in info.blocks:
            self.block_index.pop(b.id, None)
        info.blocks = blocks
        info.ocr_loaded = True
        self.blocks_by_page[page_index] = blocks
        for b in blocks:
            self.block_index[b.id] = b

    def page_has_ops(self, page_index: int) -> bool:
        return any(op.page == page_index for op in self.ops)

    def can_ocr(self, page_index: int) -> bool:
        info = self.page_infos[page_index]
        if self.page_has_ops(page_index):
            return False
        if info.kind == "scan":
            return (not info.ocr_loaded) or len(info.blocks) == 0
        return True

    # ---------- Edit Operations ----------
    def make_default_op(self, block: TextBlock, text: Optional[str] = None) -> EditOp:
        """Generate default edit parameters for a text block (used for the dialog's initial state)."""
        existing = self.op_for_block(block.id)
        if existing is not None:
            return existing.copy()
        source_page = self.doc[block.page]
        wrap = block.kind == "scan" and False
        if block.kind == "digital":
            choice = self.catalog.resolve_digital(block, text if text is not None else block.text, self.doc, source_page)
            family = choice.family_key
            bold, italic = choice.bold, choice.italic
            note = choice.note
        else:
            family = block.font_family
            bold, italic = block.bold, block.italic
            note = f"Visual match: {self.catalog.display(family)}"
        return EditOp(
            id=new_op_id(),
            page=block.page,
            block_id=block.id,
            kind=block.kind,
            rect=block.rect,
            original_text=block.text,
            new_text=block.text if text is None else text,
            font_family=family,
            font_size=block.font_size,
            color=block.color,
            bold=bold,
            italic=italic,
            angle=block.angle,
            is_new=False,
            origin=block.origin,
            align="left",
            auto_fit=True,
            wrap=wrap,
            line_height=0.0,
            bg_color=block.bg_color,
            padding=0.0,
        )

    def make_matched_scan_op(self, block: TextBlock, text: Optional[str] = None):
        """Generate edit parameters with visual font matching results for scanned text blocks; returns (EditOp, ScanFontMatch|None)."""
        op = self.make_default_op(block, text)
        if block.kind != "scan":
            return op, None
        match = None
        try:
            match = self.match_scan_font_for_block(block, block.text)
        except Exception:
            traceback.print_exc()
            match = None
        if match is None:
            return op, None
        if self.catalog.exists(match.family_key):
            op.font_family = match.family_key
        style_ok = self.catalog.style_available(op.font_family, bool(match.bold), bool(match.italic))
        op.bold = bool(match.bold) if style_ok else False
        op.italic = bool(match.italic) if style_ok else False
        op.font_size = float(match.font_size)
        op.color = tuple(match.color)  # type: ignore[assignment]
        op.bg_color = tuple(match.bg_color)  # type: ignore[assignment]
        page_rot = int(self.page_infos[block.page].rotation or 0) % 360
        if page_rot == 0:
            op.origin = (block.rect[0], block.rect[1] + match.baseline_offset)
        else:
            # Rotated pages: map the baseline start point from visual coordinates back to the unrotated coordinate system
            vis = self.visual_rect(block.page, block.rect)
            p = pymupdf.Point(vis.x0, vis.y0 + match.baseline_offset) * self._derotation_matrices[block.page]
            op.origin = (float(p.x), float(p.y))
        return op, match

    def make_new_op(
        self,
        page_index: int,
        rect: tuple[float, float, float, float],
        kind: str,
        text: str,
        font_family: str,
        font_size: float,
        color: tuple[int, int, int],
        bold: bool = False,
        italic: bool = False,
        align: str = "left",
        auto_fit: bool = True,
        wrap: bool = True,
        bg_color: Optional[tuple[int, int, int]] = None,
    ) -> EditOp:
        if kind == "digital" and self.page_info(page_index).ocr_loaded and self.blocks_by_page.get(page_index):
            # The page is already covered by OCR text blocks; overlaying new text as on a scan is safer
            kind = self.blocks_by_page[page_index][0].kind
        return EditOp(
            id=new_op_id(),
            page=page_index,
            block_id="add-" + new_op_id(),
            kind=kind,
            rect=rect_tuple(pymupdf.Rect(*rect)),
            original_text="",
            new_text=text,
            font_family=font_family,
            font_size=font_size,
            color=color,
            bold=bold,
            italic=italic,
            # New scanned text on rotated pages must be rotated back in the unrotated coordinate system to appear horizontal on the page
            angle=(-float(self.page_infos[page_index].rotation % 360) if kind == "scan" else 0.0),
            is_new=True,
            origin=None,
            align=align,
            auto_fit=auto_fit,
            wrap=wrap,
            line_height=0.0,
            bg_color=bg_color,
            padding=2.0,
        )

    def _push_history(self) -> None:
        snap = [op.copy() for op in self.ops]
        self._history = self._history[: self._hist_index + 1] + [snap]
        if len(self._history) > 80:
            self._history = self._history[-80:]
        self._hist_index = len(self._history) - 1

    def upsert_op(self, op: EditOp) -> None:
        """Add or replace an operation for the same text block and record it in undo history."""
        new_ops: list[EditOp] = []
        replaced = False
        for existing in self.ops:
            if existing.block_id == op.block_id:
                if not replaced:
                    new_ops.append(op.copy())
                    replaced = True
                # Keep only the last operation for the same block
            else:
                new_ops.append(existing)
        if not replaced:
            new_ops.append(op.copy())
        self.ops = new_ops
        self._rebuild()
        self._push_history()

    def delete_block(self, block_id: str) -> None:
        block = self.block_by_id(block_id)
        if block is None:
            return
        current = self.op_for_block(block_id)
        if current is not None and current.is_new:
            # Newly added text boxes are removed directly
            self.ops = [op for op in self.ops if not (op.block_id == block_id and op.is_new)]
            self._rebuild()
            self._push_history()
            return
        base = current.copy() if current is not None else self.make_default_op(block, "")
        base.new_text = ""
        if current is None:
            base.new_text = ""
        self.upsert_op(base)

    def undo(self) -> bool:
        if self._hist_index <= 0:
            return False
        self._hist_index -= 1
        self.ops = [op.copy() for op in self._history[self._hist_index]]
        self._rebuild()
        return True

    def redo(self) -> bool:
        if self._hist_index >= len(self._history) - 1:
            return False
        self._hist_index += 1
        self.ops = [op.copy() for op in self._history[self._hist_index]]
        self._rebuild()
        return True

    @property
    def can_undo(self) -> bool:
        return self._hist_index > 0

    @property
    def can_redo(self) -> bool:
        return self._hist_index < len(self._history) - 1

    # ---------- Rendering and Coordinates ----------
    def render_page(self, page_index: int, zoom: float) -> pymupdf.Pixmap:
        page = self.doc[page_index]
        mat = pymupdf.Matrix(zoom, zoom)
        return page.get_pixmap(matrix=mat, alpha=False)

    def render_page_bgr(self, page_index: int, scale: float) -> tuple[np.ndarray, float]:
        page = self.doc[page_index]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        bgr = np.ascontiguousarray(arr[:, :, :3][:, :, ::-1])
        return bgr, scale

    def visual_rect(self, page_index: int, rect: tuple[float, float, float, float]) -> pymupdf.Rect:
        r = pymupdf.Rect(*rect) * self._rotation_matrices[page_index]
        return pymupdf.Rect(min(r.x0, r.x1), min(r.y0, r.y1), max(r.x0, r.x1), max(r.y0, r.y1))

    def rotation_matrix(self, page_index: int) -> pymupdf.Matrix:
        return self._rotation_matrices[page_index]

    def derotation_matrix(self, page_index: int) -> pymupdf.Matrix:
        return self._derotation_matrices[page_index]

    def unrotate_point(self, page_index: int, visual_point: pymupdf.Point) -> pymupdf.Point:
        return visual_point * self._derotation_matrices[page_index]

    def match_scan_font_for_block(self, block: TextBlock, text: Optional[str] = None):
        """Perform visual font matching for scanned text blocks, estimating font/size/color/baseline."""
        if block.kind != "scan":
            return None
        page = self.doc[block.page]
        scale = 3.0
        margin = 3.0
        rotation = int(self.page_infos[block.page].rotation or 0) % 360
        bgr = None
        if rotation == 0:
            clip = pymupdf.Rect(block.rect) + (-margin, -margin, margin, margin)
            clip = clip & page.rect
            pix = page.get_pixmap(clip=clip, matrix=pymupdf.Matrix(scale, scale), alpha=False)
            top_offset = block.rect[1] - clip.y0  # Distance from crop top to text block top (points)
        else:
            # Rotated pages: render the full page (always in final visual orientation), then crop by visual coordinates
            pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            arr_full = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            sx = pix.width / max(1.0, float(self.page_infos[block.page].width))
            sy = pix.height / max(1.0, float(self.page_infos[block.page].height))
            vis = self.visual_rect(block.page, block.rect)
            vx0 = max(0.0, vis.x0 - margin)
            vy0 = max(0.0, vis.y0 - margin)
            vx1 = min(float(self.page_infos[block.page].width), vis.x1 + margin)
            vy1 = min(float(self.page_infos[block.page].height), vis.y1 + margin)
            px0, py0 = int(vx0 * sx), int(vy0 * sy)
            px1, py1 = int(vx1 * sx), int(vy1 * sy)
            bgr = np.ascontiguousarray(arr_full[py0:py1, px0:px1, :3][:, :, ::-1])
            top_offset = margin  # Only for baseline estimation relative to the visual top
        if bgr is None:
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            bgr = np.ascontiguousarray(arr[:, :, :3][:, :, ::-1])
        angle_vis = float(block.angle or 0.0) + rotation
        match = self.catalog.match_scan_font(
            bgr,
            text if text is not None else block.text,
            render_scale=scale,
            deskew_deg=angle_vis,
        )
        match.baseline_offset = match.baseline_px / scale - top_offset
        return match

    # ---------- Export ----------
    def export(self, out_path: str) -> None:
        doc = self._open_source()
        try:
            errors = self._apply_all_ops(doc)
            if errors:
                raise PdfOpenError("；".join(errors))
            # Keep only the glyphs actually used, avoiding embedding the entire Chinese font in the output file
            try:
                doc.subset_fonts(verbose=False)
            except Exception:
                pass
            doc.save(out_path, garbage=3, deflate=True)
        finally:
            doc.close()

    def close(self) -> None:
        try:
            self.doc.close()
        except Exception:
            pass
