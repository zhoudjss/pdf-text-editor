"""Shared logic for text layout and writing to PDF."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pymupdf

from .fonts import has_cjk


@dataclass
class TextLayout:
    lines: list[str]
    widths: list[float]
    fontsize: float
    line_step: float


NO_LINE_START = set("，。、；：？！）》」』】〕〉…,.;:!?)]}%”’")
NO_LINE_END = set("（《「『【〔〈([{“‘")


def _wrap_paragraph(text: str, font: pymupdf.Font, fontsize: float, max_width: float) -> list[str]:
    if not text:
        return [""]
    lines: list[str] = []
    cur = ""
    for ch in text:
        candidate = cur + ch
        if not cur or font.text_length(candidate, fontsize) <= max_width:
            cur = candidate
            continue
        # When wrapping: handle prohibited line-start punctuation by keeping it on the previous line
        if ch in NO_LINE_START and len(cur) >= 2:
            lines.append(cur + ch)
            cur = ""
            continue
        # Line-end opening bracket prohibition: move the opening bracket to the next line
        if cur and cur[-1] in NO_LINE_END and len(cur) >= 2:
            lines.append(cur[:-1])
            cur = cur[-1] + ch
            continue
        # Wrap English words as whole words where possible
        if ord(ch) < 128 and ch != " " and not has_cjk(cur):
            idx = cur.rfind(" ")
            if idx > 0:
                lines.append(cur[:idx])
                cur = cur[idx + 1 :] + ch
                continue
        if ch == " ":
            lines.append(cur)
            cur = ""
            continue
        lines.append(cur)
        cur = ch
    if cur or not lines:
        lines.append(cur)
    return lines


def wrap_text(text: str, font: pymupdf.Font, fontsize: float, max_width: float) -> list[str]:
    out: list[str] = []
    for para in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        out.extend(_wrap_paragraph(para, font, fontsize, max_width))
    return out


def plan_layout(
    text: str,
    font: pymupdf.Font,
    fontsize: float,
    max_width: float,
    max_height: Optional[float],
    *,
    wrap: bool,
    auto_fit: bool,
    line_height: float = 1.25,
    min_fontsize: float = 4.0,
    fit_width: bool = True,
    width_slack: float = 0.5,
) -> TextLayout:
    """Lay out text within the given width and height; with auto_fit, shrink the font size until it fits."""
    lh = line_height if line_height and line_height > 0.5 else 1.25
    fs = max(1.0, float(fontsize))
    text = text if text is not None else ""
    max_width = max(2.0, float(max_width))
    min_fs = min(min_fontsize, fs)

    def build(size: float):
        if wrap:
            lines = wrap_text(text, font, size, max_width)
        else:
            lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if lines == [""]:
                lines = [""]
        widths = [font.text_length(line, size) for line in lines]
        step = size * lh
        total_h = step * max(0, len(lines) - 1) + size
        return lines, widths, step, total_h

    lines, widths, step, total_h = build(fs)
    if auto_fit:
        guard = 0
        while guard < 240:
            guard += 1
            too_wide = fit_width and max(widths, default=0.0) > max_width + width_slack
            too_tall = max_height is not None and total_h > max_height + 0.35
            if not too_wide and not too_tall:
                break
            if fs <= min_fs + 1e-6:
                break
            new_fs = max(min_fs, fs * 0.96)
            if new_fs == fs:
                break
            fs = new_fs
            lines, widths, step, total_h = build(fs)
    return TextLayout(lines, widths, fs, step)


def _color01(color: tuple[int, int, int]) -> tuple[float, float, float]:
    return tuple(max(0.0, min(1.0, c / 255.0)) for c in color)  # type: ignore[return-value]


def paint_text(
    page: pymupdf.Page,
    op,
    font: pymupdf.Font,
    fontfile: Optional[str],
    alias: str,
) -> None:
    """Write new text to the page according to the EditOp description."""
    text = op.new_text or ""
    if not text:
        return
    pad = max(0.0, float(op.padding or 0.0))
    max_w = max(2.0, op.width - 2 * pad)
    max_h = max(2.0, op.height - 2 * pad)
    lh = op.line_height if op.line_height and op.line_height > 0.5 else 1.25
    existing_digital = (not op.is_new) and op.kind == "digital" and op.origin is not None

    if existing_digital:
        layout = plan_layout(
            text,
            font,
            op.font_size,
            max_w,
            None,
            wrap=op.wrap,
            auto_fit=op.auto_fit,
            line_height=lh,
            fit_width=True,
            width_slack=0.6,
        )
        base_x, base_y = float(op.origin[0]), float(op.origin[1])
        baseline_ys = [base_y + i * layout.line_step for i in range(len(layout.lines))]
        xs = [base_x for _ in layout.lines]
    else:
        # Scans or text added via text boxes: lay out by rectangular area
        constrain_height = bool(op.is_new or op.wrap or "\n" in text)
        layout = plan_layout(
            text,
            font,
            op.font_size,
            max_w,
            max_h if constrain_height else None,
            wrap=op.wrap,
            auto_fit=op.auto_fit,
            line_height=lh,
            fit_width=True,
            width_slack=0.5,
        )
        if op.origin is not None and not op.is_new:
            # Scans: use the original baseline obtained from visual font matching
            first_baseline = float(op.origin[1])
        else:
            first_baseline = op.rect[1] + pad + layout.fontsize * 0.86
        baseline_ys = [first_baseline + i * layout.line_step for i in range(len(layout.lines))]
        xs = []
        for w in layout.widths:
            if op.origin is not None and not op.is_new:
                base_x = float(op.origin[0])
                if op.align == "center":
                    xs.append(base_x + (op.width - w) / 2.0)
                elif op.align == "right":
                    xs.append(op.rect[2] - pad - w)
                else:
                    xs.append(base_x if op.align == "left" else op.rect[0] + pad)
            elif op.align == "center":
                xs.append(op.rect[0] + (op.width - w) / 2.0)
            elif op.align == "right":
                xs.append(op.rect[2] - pad - w)
            else:
                xs.append(op.rect[0] + pad)

    color = _color01(op.color)
    morph = None
    for line, x, y in zip(layout.lines, xs, baseline_ys):
        if not line:
            continue
        point = pymupdf.Point(x, y)
        m = None
        if abs(float(op.angle or 0.0)) > 0.05:
            # With a baseline anchor, rotate around the baseline start point so the first line's start does not drift; otherwise rotate around the text box's top-left corner
            pivot = pymupdf.Point(op.origin[0], op.origin[1]) if op.origin is not None else pymupdf.Point(
                op.rect[0], op.rect[1]
            )
            m = (pivot, pymupdf.Matrix(float(op.angle)))
        kwargs = dict(
            fontsize=layout.fontsize,
            fontname=alias,
            color=color,
            overlay=True,
        )
        if fontfile:
            kwargs["fontfile"] = fontfile
        if m is not None:
            kwargs["morph"] = m
        page.insert_text(point, line, **kwargs)
