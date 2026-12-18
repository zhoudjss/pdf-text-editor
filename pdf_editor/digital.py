"""Text extraction and rewriting for digital text-layer PDFs."""
from __future__ import annotations

from typing import Optional

import pymupdf

from .fonts import FontCatalog, get_catalog, has_cjk
from .layout import paint_text
from .models import EditOp, TextBlock, rect_tuple


def _span_color(color: int) -> tuple[int, int, int]:
    try:
        c = int(color)
    except Exception:
        return (25, 25, 25)
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


def _flags(flags: int) -> tuple[bool, bool, bool, bool]:
    """Return (italic, serif, mono, bold)."""
    flags = int(flags or 0)
    return (bool(flags & 2), bool(flags & 4), bool(flags & 8), bool(flags & 16))


def extract_digital_blocks(doc, page_index: int) -> list[TextBlock]:
    """Extract visible page text and merge text with the same style into clickable text blocks."""
    page = doc[page_index]
    try:
        data = page.get_text("dict")
    except Exception:
        return []

    raw_groups: list[dict] = []
    for block in data.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            spans = []
            for span in line.get("spans", []):
                txt = span.get("text", "")
                if not txt or not txt.strip():
                    continue
                if span.get("alpha", 255) == 0:
                    continue
                bbox = span.get("bbox")
                if not bbox:
                    continue
                spans.append(span)
            spans.sort(key=lambda s: (s["bbox"][0], s["bbox"][1]))
            current: Optional[dict] = None

            def flush():
                nonlocal current
                if current is not None:
                    raw_groups.append(current)
                    current = None

            for span in spans:
                text = span["text"]
                size = float(span.get("size", 12.0) or 12.0)
                color = _span_color(span.get("color", 0))
                font = span.get("font", "") or ""
                flags = int(span.get("flags", 0) or 0)
                origin = span.get("origin", (span["bbox"][0], span["bbox"][3]))
                sb = span["bbox"]
                key = (font, round(size, 2), color, flags)
                if current is not None:
                    last = current
                    gap = float(sb[0]) - float(last["bbox"][2])
                    same_line = abs(float(origin[1]) - float(last["origin"][1])) <= max(1.0, size * 0.28)
                    merge_limit = max(1.5, size * 0.55)
                    if same_line and key == last["key"] and -size * 0.2 <= gap <= merge_limit:
                        add_space = False
                        if gap > size * 0.20:
                            prev_ch = last["text"][-1:] if last["text"] else ""
                            next_ch = text[:1]
                            if not (prev_ch.is_cjk if hasattr(prev_ch, "is_cjk") else False):
                                if not (has_cjk(prev_ch) and has_cjk(next_ch)):
                                    add_space = True
                        if add_space and not last["text"].endswith(" ") and not text.startswith(" "):
                            last["text"] += " "
                        last["text"] += text
                        last["bbox"] = (
                            min(last["bbox"][0], sb[0]),
                            min(last["bbox"][1], sb[1]),
                            max(last["bbox"][2], sb[2]),
                            max(last["bbox"][3], sb[3]),
                        )
                        continue
                flush()
                current = {
                    "key": key,
                    "text": text,
                    "font": font,
                    "size": size,
                    "color": color,
                    "flags": flags,
                    "bbox": tuple(float(v) for v in sb),
                    "origin": (float(origin[0]), float(origin[1])),
                }
            flush()

    blocks: list[TextBlock] = []
    for i, g in enumerate(raw_groups):
        txt = g["text"].replace("\xa0", " ").strip()
        if not txt:
            continue
        x0, y0, x1, y1 = g["bbox"]
        # Guard against abnormally narrow/tall bboxes
        if x1 - x0 < 0.5 or y1 - y0 < 1.0:
            continue
        italic, serif, mono, bold = _flags(g["flags"])
        blocks.append(
            TextBlock(
                id=f"p{page_index}-d{i:03d}",
                page=page_index,
                kind="digital",
                rect=(x0, y0, x1, y1),
                text=txt,
                font_family="msyh",
                font_size=max(1.0, g["size"]),
                color=g["color"],
                bold=bold,
                italic=italic,
                raw_font=g["font"],
                origin=g["origin"],
                serif=serif,
                mono=mono,
            )
        )
    blocks.sort(key=lambda b: (round(b.rect[1], 1), b.rect[0]))
    return blocks


def _font_for_op(catalog: FontCatalog, op: EditOp, text: str, source_block: Optional[TextBlock], doc, page):
    """Return (pymupdf.Font, font file path, alias, description)."""
    path: Optional[str] = None
    family_key = op.font_family
    bold, italic = op.bold, op.italic

    if source_block is not None and not op.is_new:
        choice = catalog.resolve_digital(source_block, text, doc, page)
        if (
            op.font_family == choice.family_key
            and bool(op.bold) == bool(choice.bold)
            and bool(op.italic) == bool(choice.italic)
        ):
            if choice.source == "embedded" and choice.embedded_xref:
                try:
                    name, ext, ftype, buf = doc.extract_font(choice.embedded_xref)
                    if buf:
                        path = catalog.write_temp_font(buf, ext)
                except Exception:
                    path = None
            if path is None:
                path = choice.path or catalog.path_for(choice.family_key, op.bold, op.italic)
                family_key = choice.family_key
        else:
            path = catalog.path_for(op.font_family, op.bold, op.italic)
    else:
        path = catalog.path_for(op.font_family, op.bold, op.italic)

    if not catalog.exists(family_key):
        family_key = catalog.default_family(text)
        path = catalog.path_for(family_key, bold, italic)
    # Chinese characters must use a font that contains Chinese glyphs
    if text and has_cjk(text):
        fam = catalog.families.get(family_key)
        if fam is not None and not fam.cjk:
            family_key = "msyh" if catalog.exists("msyh") else catalog.default_family(text)
            path = catalog.path_for(family_key, bold, italic)

    if path:
        try:
            font = pymupdf.Font(fontfile=path)
        except Exception:
            font = pymupdf.Font("helv")
            path = None
    else:
        font = pymupdf.Font("helv")
    alias = "PE" + "".join(ch for ch in op.id if ch.isalnum())[-10:]
    return font, path, alias


def apply_digital_op(
    page: pymupdf.Page,
    op: EditOp,
    catalog: FontCatalog,
    source_block: Optional[TextBlock] = None,
    doc=None,
) -> None:
    """Apply one edit on a digital text page: delete old text first, then write new text."""
    if not op.is_new:
        rect = pymupdf.Rect(op.rect)
        if rect.is_empty or rect.is_infinite:
            return
        # No fill color added; only delete text, without touching images or vector lines
        page.add_redact_annot(rect, fill=False, cross_out=False)
        page.apply_redactions(
            images=pymupdf.PDF_REDACT_IMAGE_NONE,
            graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
            text=pymupdf.PDF_REDACT_TEXT_REMOVE,
        )
    if not op.new_text:
        return
    assert doc is not None
    font, path, alias = _font_for_op(catalog, op, op.new_text, source_block, doc, page)
    paint_text(page, op, font, path, alias)
