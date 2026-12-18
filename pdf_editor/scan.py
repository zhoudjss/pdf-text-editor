"""Scanned/image pages: offline OCR, background repair, and text overlay."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np
import pymupdf

from .fonts import FontCatalog, get_catalog, has_cjk
from .layout import paint_text
from .models import EditOp, TextBlock, rect_tuple


@dataclass
class OcrItem:
    quad: list[tuple[float, float]]  # Pixel coordinates, order: top-left, top-right, bottom-right, bottom-left
    text: str
    score: float


class ScanEngine:
    """Lazy-loading wrapper for RapidOCR (ONNX Runtime)."""

    def __init__(self) -> None:
        self._engine = None

    def _ensure(self):
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        return self._engine

    def recognize(self, bgr_image: np.ndarray) -> list[OcrItem]:
        engine = self._ensure()
        result, _ = engine(bgr_image)
        items: list[OcrItem] = []
        if not result:
            return items
        for entry in result:
            try:
                box, text, score = entry[0], entry[1], entry[2]
            except Exception:
                continue
            text = str(text or "").strip()
            if not text:
                continue
            pts = [(float(p[0]), float(p[1])) for p in box]
            if len(pts) != 4:
                continue
            try:
                sc = float(score)
            except Exception:
                sc = 0.0
            items.append(OcrItem(pts, text, sc))
        return items


_scan_engine_singleton: Optional[ScanEngine] = None


def get_scan_engine() -> ScanEngine:
    """Reuse the same OCR engine within the process to avoid reloading models across pages."""
    global _scan_engine_singleton
    if _scan_engine_singleton is None:
        _scan_engine_singleton = ScanEngine()
    return _scan_engine_singleton


def _order_quad_points(quad: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Ensure the four points are in top-left, top-right, bottom-right, bottom-left order."""
    pts = np.array(quad, dtype=np.float32).reshape(4, 2)
    s = pts.sum(axis=1)
    d = np.diff(pts, axis=1).reshape(-1)
    tl = pts[np.argmin(s)]
    br = pts[np.argmax(s)]
    tr = pts[np.argmin(d)]
    bl = pts[np.argmax(d)]
    # Deduplication guard (argmin may repeat at extreme skew)
    ordered = [tl, tr, br, bl]
    if len({tuple(p) for p in ordered}) < 4:
        ordered = [tuple(p) for p in pts]
    return [(float(x), float(y)) for x, y in ordered]


def estimate_scan_scale(page: pymupdf.Page) -> float:
    """Keep the background patch as close as possible to the original scan's resolution."""
    best = 0.0
    try:
        for info in page.get_image_info():
            w = info.get("width") or 0
            bbox = info.get("bbox")
            if bbox is not None and w > 0:
                bw = float(bbox[2]) - float(bbox[0])
                if bw > 10:
                    best = max(best, float(w) / bw)
    except Exception:
        best = 0.0
    scale = best if best > 0 else 2.4
    scale = max(2.0, min(4.5, scale))
    pw, ph = float(page.rect.width), float(page.rect.height)
    if pw > 1 and ph > 1:
        max_scale = math.sqrt(14_000_000.0 / (pw * ph))
        scale = min(scale, max(1.5, max_scale))
    return scale


def ocr_page_image(
    bgr_image: np.ndarray,
    scale: float,
    page: pymupdf.Page,
    page_index: int,
    catalog: Optional[FontCatalog] = None,
) -> list[TextBlock]:
    """Run OCR on the full-page rendered image (BGR, pixel coordinates) and convert it into PDF text blocks."""
    catalog = catalog or get_catalog()
    engine = ScanEngine()
    items = engine.recognize(bgr_image)
    return ocr_items_to_blocks(items, bgr_image, scale, page, page_index, catalog)


def ocr_items_to_blocks(
    items: list[OcrItem],
    bgr_image: np.ndarray,
    scale: float,
    page: pymupdf.Page,
    page_index: int,
    catalog: FontCatalog,
    rotation: Optional[int] = None,
    derotation_matrix: Optional[pymupdf.Matrix] = None,
) -> list[TextBlock]:
    h_img, w_img = bgr_image.shape[:2]
    rot = int(page.rotation if rotation is None else rotation) % 360
    derot = derotation_matrix if derotation_matrix is not None else page.derotation_matrix
    blocks: list[TextBlock] = []

    for idx, item in enumerate(items):
        pts = _order_quad_points(item.quad)
        tl, tr, br, bl = pts
        # OCR pixels -> visual PDF points -> unrotated PDF coordinates
        vis_pts = []
        unrot_pts = []
        for x, y in pts:
            vp = pymupdf.Point(max(0.0, min(w_img, x)) / scale, max(0.0, min(h_img, y)) / scale)
            vis_pts.append(vp)
            unrot_pts.append(vp * derot)
        xs = [p.x for p in unrot_pts]
        ys = [p.y for p in unrot_pts]
        rect = (min(xs), min(ys), max(xs), max(ys))
        # Font size is estimated from text height in the "visual orientation" (for rotated pages, the unrotated bbox width and height are swapped)
        vx = [p.x for p in vis_pts]
        vy = [p.y for p in vis_pts]
        w_pt = max(1.0, max(vx) - min(vx))
        h_pt = max(1.0, max(vy) - min(vy))

        # Skew angle (visual coordinates, positive clockwise); convert back to the unrotated coordinate system
        angle_vis = math.degrees(math.atan2(tr[1] - tl[1], tr[0] - tl[0]))
        if abs(angle_vis) < 0.35:
            angle_vis = 0.0
        angle = angle_vis - rot
        while angle <= -180:
            angle += 360
        while angle > 180:
            angle -= 360
        if abs(angle) < 0.25:
            angle = 0.0

        # Color estimation: crop using the bounding box of the rotated rectangle in the rendered image
        pxs = [p[0] for p in pts]
        pys = [p[1] for p in pts]
        cx0 = max(0, int(math.floor(min(pxs))))
        cy0 = max(0, int(math.floor(min(pys))))
        cx1 = min(w_img, int(math.ceil(max(pxs))))
        cy1 = min(h_img, int(math.ceil(max(pys))))
        crop = bgr_image[cy0:cy1, cx0:cx1] if cx1 > cx0 and cy1 > cy0 else None
        try:
            ink_rgb, bg_rgb = catalog.scan_style(crop) if crop is not None and crop.size else ((25, 25, 25), (255, 255, 255))
        except Exception:
            ink_rgb, bg_rgb = (25, 25, 25), (255, 255, 255)

        # OCR detection boxes usually hug the text tightly; font size is slightly larger than box height
        font_size = max(5.0, round(max(h_pt, w_pt / max(1.0, len(item.text) * 0.95)) * 1.02, 2))
        # Ensure font size does not become absurdly large due to abnormal detection boxes
        font_size = min(font_size, max(6.0, h_pt * 1.8))
        if angle != 0:
            font_size = max(5.0, round(h_pt * 1.02, 2))

        cjk = has_cjk(item.text)
        blocks.append(
            TextBlock(
                id=f"p{page_index}-o{idx:03d}",
                page=page_index,
                kind="scan",
                rect=rect_tuple(pymupdf.Rect(*rect)),
                text=item.text,
                font_family="msyh" if cjk else "arial",
                font_size=font_size,
                color=ink_rgb,
                bold=False,
                italic=False,
                raw_font="",
                origin=None,
                angle=angle,
                confidence=float(item.score),
                bg_color=bg_rgb,
            )
        )

    # Sort in reading order (row-major)
    blocks.sort(key=lambda b: (round(b.rect[1] / max(4.0, b.height * 0.7)), b.rect[0]))
    for i, b in enumerate(blocks):
        b.id = f"p{page_index}-o{i:03d}"
    return blocks


def _make_rgba_patch(page: pymupdf.Page, op: EditOp) -> tuple[Optional[np.ndarray], pymupdf.Rect]:
    """Erase old text: render the crop from the current page, repair the background, and return an RGBA patch and target rectangle."""
    scale = estimate_scan_scale(page)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    if pix.n < 3:
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    rgb = arr[:, :, :3]
    bgr = np.ascontiguousarray(rgb[:, :, ::-1])

    # Page dimensions and pixel mapping in visual coordinates (after rotation)
    vis_w = float(page.rect.width)
    vis_h = float(page.rect.height)
    sx = pix.width / vis_w if vis_w > 0 else scale
    sy = pix.height / vis_h if vis_h > 0 else scale

    rot = int(page.rotation or 0) % 360
    r = pymupdf.Rect(op.rect) * page.rotation_matrix  # Visual coordinate system
    vis_rect = pymupdf.Rect(min(r.x0, r.x1), min(r.y0, r.y1), max(r.x0, r.x1), max(r.y0, r.y1))
    pad_pt = max(2.2, float(op.padding or 0.0) + 1.8)
    x0 = max(0.0, vis_rect.x0 - pad_pt)
    y0 = max(0.0, vis_rect.y0 - pad_pt)
    x1 = min(vis_w, vis_rect.x1 + pad_pt)
    y1 = min(vis_h, vis_rect.y1 + pad_pt)

    px0 = max(0, int(math.floor(x0 * sx)))
    py0 = max(0, int(math.floor(y0 * sy)))
    px1 = min(pix.width, int(math.ceil(x1 * sx)))
    py1 = min(pix.height, int(math.ceil(y1 * sy)))
    if px1 - px0 < 3 or py1 - py0 < 3:
        return None, pymupdf.Rect(0, 0, 0, 0)

    crop = bgr[py0:py1, px0:px1].copy()
    if crop.size == 0:
        return None, pymupdf.Rect(0, 0, 0, 0)

    catalog = get_catalog()
    info = catalog.analyze_crop(crop)
    mask = info["mask"].astype(np.uint8)
    # Dilate to cover anti-aliased edges
    radius = max(3, int(round(min(sx, sy) * 1.35)))
    k = (radius * 2 + 1, radius * 2 + 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, k)
    mask = cv2.dilate(mask, kernel, iterations=1)
    # Clear the outermost ring so inpainting does not lack a reference boundary
    edge = max(1, radius)
    mask[:edge, :] = 0
    mask[-edge:, :] = 0
    mask[:, :edge] = 0
    mask[:, -edge:] = 0

    if int(mask.sum()) == 0:
        return None, pymupdf.Rect(0, 0, 0, 0)

    radius_inpaint = max(3.0, min(8.0, float(radius) * 1.3))
    inpainted = cv2.inpaint(crop, (mask * 255).astype(np.uint8), radius_inpaint, cv2.INPAINT_TELEA)

    # Estimate and restore paper noise to avoid an overly smooth repaired area
    try:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
        blur = cv2.medianBlur(crop, 5)
        gray_blur = cv2.cvtColor(blur, cv2.COLOR_BGR2GRAY).astype(np.float32)
        bg_pixels = (mask == 0)
        if int(bg_pixels.sum()) > 20:
            resid = gray[bg_pixels] - gray_blur[bg_pixels]
            med = float(np.median(resid))
            sigma = float(np.median(np.abs(resid - med)) * 1.4826)
            sigma = max(0.0, min(6.0, sigma))
        else:
            sigma = 0.0
        if sigma > 0.25:
            rng = np.random.default_rng((abs(hash((op.page, tuple(round(v, 1) for v in op.rect)))) % (2**32)))
            noise = rng.normal(0.0, sigma, size=mask.shape).astype(np.float32)
            inpainted = np.clip(inpainted.astype(np.float32) + noise[:, :, None], 0, 255).astype(np.uint8)
    except Exception:
        pass

    alpha = cv2.GaussianBlur((mask * 255).astype(np.uint8), (0, 0), sigmaX=0.9, sigmaY=0.9)
    rgba = np.dstack([inpainted, alpha]).astype(np.uint8)

    # Rotated pages: pre-rotate the patch in reverse so its orientation is correct after the page is displayed rotated
    if rot == 90:
        rgba = np.rot90(rgba, k=1).copy()
        crop_h, crop_w = rgba.shape[:2]
    elif rot == 180:
        rgba = np.rot90(rgba, k=2).copy()
    elif rot == 270:
        rgba = np.rot90(rgba, k=3).copy()

    # Compute the target rectangle: map the four corners of the visual rectangle back to unrotated page coordinates
    vx0, vy0 = px0 / sx, py0 / sy
    vx1, vy1 = px1 / sx, py1 / sy
    derot = page.derotation_matrix
    corners = [pymupdf.Point(vx0, vy0) * derot, pymupdf.Point(vx1, vy0) * derot,
               pymupdf.Point(vx1, vy1) * derot, pymupdf.Point(vx0, vy1) * derot]
    tx0 = min(p.x for p in corners)
    ty0 = min(p.y for p in corners)
    tx1 = max(p.x for p in corners)
    ty1 = max(p.y for p in corners)
    place = pymupdf.Rect(tx0, ty0, tx1, ty1)
    return rgba, place


def apply_scan_op(
    page: pymupdf.Page,
    op: EditOp,
    catalog: FontCatalog,
    source_block: Optional[TextBlock] = None,
    doc=None,
) -> None:
    """Apply one edit on a scanned page: repair the old text background, then overlay new text (vector text)."""
    if not op.is_new:
        rgba, place = _make_rgba_patch(page, op)
        # First clear any real text / hidden OCR text layer in the area (without touching images or lines)
        try:
            page.add_redact_annot(pymupdf.Rect(op.rect), fill=False, cross_out=False)
            page.apply_redactions(
                images=pymupdf.PDF_REDACT_IMAGE_NONE,
                graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                text=pymupdf.PDF_REDACT_TEXT_REMOVE,
            )
        except Exception:
            pass
        if rgba is not None and place.width > 0 and place.height > 0:
            # Note: rgba is internally ordered as BGR + Alpha, which matches cv2.imencode's channel convention
            ok, buf = cv2.imencode(".png", rgba)
            if ok:
                page.insert_image(place, stream=buf.tobytes(), overlay=True)
    if not op.new_text:
        return

    family = op.font_family
    if not catalog.exists(family):
        family = catalog.default_family(op.new_text)
    if has_cjk(op.new_text) and family in catalog.families and not catalog.families[family].cjk:
        family = "msyh" if catalog.exists("msyh") else catalog.default_family(op.new_text)
    path = catalog.path_for(family, op.bold, op.italic)
    if path:
        try:
            font = pymupdf.Font(fontfile=path)
        except Exception:
            font = pymupdf.Font("helv")
            path = None
    else:
        font = pymupdf.Font("helv")
    alias = "PS" + "".join(ch for ch in op.id if ch.isalnum())[-10:]
    paint_text(page, op, font, path, alias)
