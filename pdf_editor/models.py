"""Data model: page text blocks and edit operations."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from typing import Optional

RectTuple = tuple[float, float, float, float]  # x0, y0, x1, y1


def new_op_id() -> str:
    return "op-" + uuid.uuid4().hex[:12]


def rect_of(rect: RectTuple) -> "object":
    import pymupdf

    return pymupdf.Rect(*rect)


def rect_tuple(r) -> RectTuple:
    return (float(r.x0), float(r.y0), float(r.x1), float(r.y1))


@dataclass
class TextBlock:
    """An editable text block on a page (PDF coordinates, unrotated coordinate system)."""

    id: str
    page: int
    kind: str  # "digital" | "scan"
    rect: RectTuple
    text: str
    font_family: str = "msyh"
    font_size: float = 12.0
    color: tuple[int, int, int] = (25, 25, 25)
    bold: bool = False
    italic: bool = False
    raw_font: str = ""
    origin: Optional[tuple[float, float]] = None
    angle: float = 0.0  # Clockwise angle (visual coordinate system)
    confidence: float = 1.0
    serif: bool = False
    mono: bool = False
    bg_color: Optional[tuple[int, int, int]] = None
    match_note: str = ""

    @property
    def width(self) -> float:
        return max(1.0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> float:
        return max(1.0, self.rect[3] - self.rect[1])


@dataclass
class EditOp:
    """A single text modification/addition operation, replayed in order on export."""

    id: str
    page: int
    block_id: str
    kind: str  # "digital" | "scan"
    rect: RectTuple
    original_text: str
    new_text: str
    font_family: str
    font_size: float
    color: tuple[int, int, int] = (25, 25, 25)
    bold: bool = False
    italic: bool = False
    angle: float = 0.0
    is_new: bool = False
    origin: Optional[tuple[float, float]] = None
    align: str = "left"  # left / center / right
    auto_fit: bool = True
    wrap: bool = False
    line_height: float = 0.0
    bg_color: Optional[tuple[int, int, int]] = None
    padding: float = 0.0

    @property
    def width(self) -> float:
        return max(1.0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> float:
        return max(1.0, self.rect[3] - self.rect[1])

    def copy(self) -> "EditOp":
        return replace(self)


@dataclass
class PageInfo:
    index: int
    width: float
    height: float
    rotation: int
    kind: str  # "digital" | "scan"
    label: str
    ocr_loaded: bool = False
    blocks: list[TextBlock] = field(default_factory=list)
    ocr_scale: float = 0.0  # Render scale used for OCR on scanned pages


def clamp_color(value) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(round(c)))) for c in value)  # type: ignore[return-value]
