"""MCP tool execution layer: maps AI tool calls to the editor's existing editing capabilities."""
from __future__ import annotations

import json
import os
import traceback
from typing import Any, Optional

import pymupdf

from ..fonts import get_catalog, has_cjk
from ..layout import wrap_text
from ..models import EditOp, TextBlock, rect_tuple
from .mcp_schema import TOOL_NAMES


class ToolError(Exception):
    """Tool errors that can be shown directly to the model/user."""


def _ok(data: dict[str, Any]) -> tuple[str, bool]:
    return json.dumps(data, ensure_ascii=False), False


def _err(message: str, **extra: Any) -> tuple[str, bool]:
    payload = {"ok": False, "error": message}
    payload.update(extra)
    return json.dumps(payload, ensure_ascii=False), True


def _as_int(args: dict[str, Any], key: str, default: Optional[int] = None, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    value = args.get(key, default)
    if value is None:
        raise ToolError(f"Missing parameter {key}")
    if isinstance(value, bool):
        raise ToolError(f"Parameter {key} must be an integer")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        number = int(value)
        if isinstance(value, str) and str(number) != value.strip():
            raise ValueError
    except Exception:
        raise ToolError(f"Parameter {key} must be an integer")
    if minimum is not None and number < minimum:
        raise ToolError(f"Parameter {key} must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise ToolError(f"Parameter {key} must be <= {maximum}")
    return number


def _as_float(args: dict[str, Any], key: str, default: Optional[float] = None, minimum: Optional[float] = None, maximum: Optional[float] = None) -> float:
    value = args.get(key, default)
    if value is None:
        raise ToolError(f"Missing parameter {key}")
    if isinstance(value, bool):
        raise ToolError(f"Parameter {key} must be a number")
    try:
        number = float(value)
    except Exception:
        raise ToolError(f"Parameter {key} must be a number")
    if number != number or number in (float("inf"), float("-inf")):
        raise ToolError(f"Parameter {key} must be a valid number")
    if minimum is not None and number < minimum:
        raise ToolError(f"Parameter {key} must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise ToolError(f"Parameter {key} must be <= {maximum}")
    return number


def _as_bool(args: dict[str, Any], key: str) -> Optional[bool]:
    if key not in args or args[key] is None:
        return None
    value = args[key]
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "1", "yes"):
            return True
        if low in ("false", "0", "no"):
            return False
    raise ToolError(f"Parameter {key} must be a boolean true or false")


def _parse_color(value: Any, key: str = "color_hex") -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise ToolError(f"Parameter {key} must be a color in #RRGGBB format")
    text = value.strip()
    if not (len(text) == 7 and text.startswith("#")):
        raise ToolError(f"Parameter {key} must be a color in #RRGGBB format")
    try:
        return (int(text[1:3], 16), int(text[3:5], 16), int(text[5:7], 16))
    except Exception:
        raise ToolError(f"Parameter {key} must be a color in #RRGGBB format")


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _clean_text(value: Any, key: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ToolError(f"Parameter {key} must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if not allow_empty and not text.strip():
        raise ToolError(f"Parameter {key} must not be empty")
    return text


class PdfToolService:
    """One instance is held by the main window; all methods are called on the Qt main thread."""

    def __init__(self, window) -> None:
        self.window = window
        self.catalog = get_catalog()

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    def call(self, name: str, arguments: Optional[dict[str, Any]]) -> tuple[str, bool]:
        bare = str(name or "").strip()
        prefix = "pdf_editor_live_"
        if bare.startswith(prefix):
            bare = bare[len(prefix):]
        args = arguments if isinstance(arguments, dict) else {}
        if bare not in TOOL_NAMES:
            return _err(f"Unknown tool: {name}")
        handler = getattr(self, f"tool_{bare}", None)
        if handler is None:
            return _err(f"Tool not implemented: {bare}")
        try:
            return handler(args)
        except ToolError as exc:
            return _err(str(exc))
        except Exception as exc:
            traceback.print_exc()
            return _err(f"Tool execution failed: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------
    # Basic Helpers
    # ------------------------------------------------------------------
    @property
    def session(self):
        return self.window.session

    def _require_session(self):
        s = self.session
        if s is None:
            raise ToolError("No PDF is currently open. Please open a PDF file in PDF Text Editor first.")
        return s

    def _check_page(self, session, page_one_based: int) -> int:
        if page_one_based < 1 or page_one_based > session.page_count:
            raise ToolError(f"Page out of range: document has {session.page_count} pages; page numbers start at 1.")
        return page_one_based - 1

    def _ensure_ocr(self, page_index: int) -> None:
        s = self._require_session()
        info = s.page_info(page_index)
        if info.ocr_loaded:
            return
        if info.kind != "scan":
            return
        ok, message = self.window.ensure_ocr_blocking(page_index, timeout=75.0)
        if not ok:
            raise ToolError(f"OCR failed on page {page_index + 1}: {message}")
        info = s.page_info(page_index)
        if not info.blocks:
            raise ToolError(f"OCR completed on page {page_index + 1}, but no text was detected.")

    def _find_block(self, session, block_id: str) -> tuple[int, TextBlock]:
        for pi in range(session.page_count):
            for block in session.page_blocks(pi):
                if block.id == block_id:
                    return pi, block
        raise ToolError(f"Text block not found: {block_id}. Use list_blocks or search_text to get a valid block_id first.")

    @staticmethod
    def _current_text(session, block: TextBlock) -> str:
        op = session.op_for_block(block.id)
        return op.new_text if op is not None else block.text

    def _check_expected(self, session, block: TextBlock, expected: Any) -> None:
        if expected is None:
            return
        current = self._current_text(session, block)
        if expected != current:
            raise ToolError(
                f"Current text of block {block.id} does not match expected_text; it may have been modified."
                f"Current text is: {current!r}. Call list_blocks to view the latest content before retrying."
            )

    def _focus_page(self, page_index: int) -> None:
        if self.window.current_page != page_index:
            self.window._go_to_page(page_index)

    def _family_display(self, family_key: str, bold: bool, italic: bool) -> str:
        text = self.catalog.display(family_key)
        if bold:
            text += "bold"
        if italic:
            text += "italic"
        return text

    def _resolve_family(self, text: str, requested: Optional[str], fallback: str) -> tuple[str, Optional[str]]:
        """Validate the font family; when Chinese text uses a non-Chinese font, automatically switch back to Microsoft YaHei and return a hint."""
        family = requested if requested else fallback
        if not self.catalog.exists(family):
            raise ToolError(
                f"Unknown font family {family!r}. Available families: {', '.join(f.key for f in self.catalog.family_list())}"
            )
        if text and has_cjk(text):
            fam = self.catalog.families.get(family)
            if fam is not None and not fam.cjk:
                alt = "msyh" if self.catalog.exists("msyh") else self.catalog.default_family(text)
                return alt, f"Selected font {family} has no Chinese glyphs; switched to {self._family_display(alt, False, False)}."
        return family, None

    def _apply_style_args(self, op: EditOp, args: dict[str, Any], text: str) -> Optional[str]:
        note: Optional[str] = None
        if "font_family" in args and args["font_family"] is not None:
            family = args["font_family"]
            if not isinstance(family, str):
                raise ToolError("Parameter font_family must be a string")
            if not self.catalog.exists(family):
                raise ToolError(
                    f"Unknown font family {family!r}. Available families: {', '.join(f.key for f in self.catalog.family_list())}"
                )
            op.font_family = family
        if "font_size" in args and args["font_size"] is not None:
            op.font_size = _as_float(args, "font_size", minimum=4.0, maximum=200.0)
        if "color_hex" in args and args["color_hex"] is not None:
            op.color = _parse_color(args["color_hex"])  # type: ignore[assignment]
        for key in ("bold", "italic"):
            if key in args and args[key] is not None:
                setattr(op, key, bool(_as_bool(args, key)))
        if "align" in args and args["align"] is not None:
            align = args["align"]
            if align not in ("left", "center", "right"):
                raise ToolError("Parameter align can only be left, center, or right")
            op.align = align
        if "auto_fit" in args and args["auto_fit"] is not None:
            op.auto_fit = bool(_as_bool(args, "auto_fit"))
        if "wrap" in args and args["wrap"] is not None:
            op.wrap = bool(_as_bool(args, "wrap"))
        # Chinese font protection
        if has_cjk(text):
            fam = self.catalog.families.get(op.font_family)
            if fam is not None and not fam.cjk:
                alt = "msyh" if self.catalog.exists("msyh") else self.catalog.default_family(text)
                op.font_family = alt
                note = f"Selected font has no Chinese glyphs; switched to {self._family_display(alt, op.bold, op.italic)}."
        return note

    def _op_summary(self, session, op: EditOp) -> dict[str, Any]:
        return {
            "block_id": op.block_id,
            "page": op.page + 1,
            "kind": op.kind,
            "text": op.new_text,
            "font_family": op.font_family,
            "font": self._family_display(op.font_family, op.bold, op.italic),
            "font_size": round(float(op.font_size), 2),
            "color": _hex(op.color),
            "align": op.align,
            "auto_fit": bool(op.auto_fit),
            "wrap": bool(op.wrap),
            "is_new": bool(op.is_new),
            "dirty": bool(self.window._is_dirty()),
            "undo_available": bool(session.can_undo),
            "redo_available": bool(session.can_redo),
        }

    # ------------------------------------------------------------------
    # Query tools
    # ------------------------------------------------------------------
    def tool_get_document_info(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self.session
        if s is None:
            return _err("No PDF is currently open. Please open a PDF file in the editor first, then ask me to proceed.")
        pages = []
        for i, info in enumerate(s.page_infos):
            pages.append(
                {
                    "page": i + 1,
                    "type": info.kind,
                    "width_pt": round(float(info.width), 2),
                    "height_pt": round(float(info.height), 2),
                    "blocks_count": len(info.blocks),
                    "ocr_loaded": bool(info.ocr_loaded),
                    "modified_count": len(s.ops_for_page(i)),
                }
            )
        selected = None
        if self.window.selected_id:
            for b in s.page_blocks(self.window.current_page):
                if b.id == self.window.selected_id:
                    selected = {
                        "block_id": b.id,
                        "page": self.window.current_page + 1,
                        "text": self._current_text(s, b),
                    }
                    break
        data = {
            "ok": True,
            "app": "PDF Text Editor",
            "document_open": True,
            "file_name": os.path.basename(s.path),
            "page_count": s.page_count,
            "current_page": self.window.current_page + 1,
            "dirty": bool(self.window._is_dirty()),
            "modified_total": len(s.ops),
            "selected": selected,
            "pages": pages,
            "hint": "Use list_blocks to view digital pages; for scanned pages not yet OCR'd, recognition runs automatically when list_blocks or ocr_page is called. Changes are not saved automatically.",
        }
        return _ok(data)

    def _block_item(self, s, page_index: int, block: TextBlock) -> dict[str, Any]:
        op = s.op_for_block(block.id)
        current = op.new_text if op is not None else block.text
        item: dict[str, Any] = {
            "block_id": block.id,
            "text": current,
            "kind": block.kind,
            "edited": op is not None,
        }
        if op is not None:
            item["is_new"] = bool(op.is_new)
            if not op.is_new and current != block.text:
                item["original_text"] = block.text
            family = op.font_family
            font_size = op.font_size
            bold, italic = op.bold, op.italic
            item["color"] = _hex(op.color)
            item["align"] = op.align
        else:
            family, font_size, bold, italic = block.font_family, block.font_size, block.bold, block.italic
            item["color"] = _hex(block.color)
            if block.kind == "digital":
                try:
                    choice = self.catalog.resolve_digital(block, block.text, s.doc, s.doc[page_index])
                    family, bold, italic = choice.family_key, choice.bold, choice.italic
                except Exception:
                    pass
            elif block.kind == "scan" and not op:
                item["ocr_confidence"] = round(float(block.confidence), 3)
        item["font_family"] = family
        item["font"] = self._family_display(family, bool(bold), bool(italic))
        item["font_size"] = round(float(font_size), 2)
        vr = s.visual_rect(page_index, block.rect)
        item["rect"] = [round(float(vr.x0), 2), round(float(vr.y0), 2), round(float(vr.x1), 2), round(float(vr.y1), 2)]
        if current == "" and op is not None and not op.is_new:
            item["note"] = "This text block has been deleted (can be restored via editing)"
        return item

    def tool_list_blocks(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        page_no = _as_int(args, "page", minimum=1)
        pi = self._check_page(s, page_no)
        limit = _as_int(args, "limit", default=200, minimum=1, maximum=500)
        query = args.get("query")
        if query is not None and not isinstance(query, str):
            raise ToolError("Parameter query must be a string")
        self._ensure_ocr(pi)
        info = s.page_info(pi)
        blocks = s.page_blocks(pi)
        items = []
        total_matched = 0
        q = (query or "").casefold()
        for block in blocks:
            op = s.op_for_block(block.id)
            current = op.new_text if op is not None else block.text
            if q and q not in current.casefold() and q not in block.text.casefold():
                continue
            total_matched += 1
            if len(items) < limit:
                items.append(self._block_item(s, pi, block))
        data = {
            "ok": True,
            "page": pi + 1,
            "page_type": info.kind,
            "page_width_pt": round(float(info.width), 2),
            "page_height_pt": round(float(info.height), 2),
            "ocr_loaded": bool(info.ocr_loaded),
            "total_blocks": len(blocks),
            "total_matched": total_matched,
            "returned": len(items),
            "truncated": total_matched > len(items),
            "blocks": items,
            "coordinate_origin": "visual page top-left, unit pt",
        }
        return _ok(data)

    def tool_search_text(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        query = args.get("query")
        if not isinstance(query, str) or not query.strip():
            raise ToolError("Parameter query must be a non-empty string")
        q = query.casefold()
        limit = _as_int(args, "limit", default=30, minimum=1, maximum=100)
        page_arg = args.get("page")
        if page_arg is not None:
            pi = self._check_page(s, _as_int(args, "page", minimum=1))
            pages = [pi]
            self._ensure_ocr(pi)
        else:
            pages = list(range(s.page_count))
        matches = []
        skipped_pages = []
        for pi in pages:
            info = s.page_info(pi)
            if info.kind == "scan" and not info.ocr_loaded:
                skipped_pages.append(pi + 1)
                continue
            for block in s.page_blocks(pi):
                current = self._current_text(s, block)
                if q in current.casefold():
                    op = s.op_for_block(block.id)
                    matches.append(
                        {
                            "page": pi + 1,
                            "block_id": block.id,
                            "text": current if len(current) <= 240 else current[:237] + "...",
                            "kind": block.kind,
                            "edited": op is not None,
                        }
                    )
                    if len(matches) >= limit:
                        break
            if len(matches) >= limit:
                break
        data: dict[str, Any] = {"ok": True, "query": query, "returned": len(matches), "matches": matches}
        if skipped_pages:
            data["skipped_scan_pages"] = skipped_pages
            data["hint"] = "Some scanned pages not yet OCR'd were not searched; call ocr_page on those pages or specify page and retry."
        return _ok(data)

    def tool_ocr_page(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        page_no = _as_int(args, "page", minimum=1)
        pi = self._check_page(s, page_no)
        info = s.page_info(pi)
        if info.kind != "scan":
            return _ok({"ok": True, "page": page_no, "page_type": info.kind, "message": "This page is a digital text page and does not need OCR.", "blocks_count": len(info.blocks)})
        if not info.ocr_loaded or not info.blocks:
            self._ensure_ocr(pi)
        info = s.page_info(pi)
        return _ok(
            {
                "ok": True,
                "page": page_no,
                "page_type": info.kind,
                "ocr_loaded": bool(info.ocr_loaded),
                "blocks_count": len(info.blocks),
                "message": "OCR complete; use list_blocks to view the text blocks on this page.",
            }
        )

    # ------------------------------------------------------------------
    # Editing tools
    # ------------------------------------------------------------------
    def tool_edit_text(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        block_id = args.get("block_id")
        if not isinstance(block_id, str) or not block_id.strip():
            raise ToolError("Parameter block_id must be a non-empty string")
        new_text = _clean_text(args.get("new_text"), "new_text")
        pi, block = self._find_block(s, block_id)
        self._check_expected(s, block, args.get("expected_text"))
        op = s.op_for_block(block_id)
        old_text = op.new_text if op is not None else block.text
        if op is not None:
            base = op.copy()
        elif block.kind == "scan":
            base, _match = s.make_matched_scan_op(block)
        else:
            base = s.make_default_op(block)
        base.new_text = new_text
        note = self._apply_style_args(base, args, new_text)
        # Switch to the target page and execute, so the canvas displays changes in real time
        self._focus_page(pi)
        s.upsert_op(base)
        self.window.selected_id = block_id
        self.window._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        self.window._set_status(f"AI Assistant edited text on page {pi + 1} (Ctrl+Z to undo).")
        result = {"ok": True, "page": pi + 1, "old_text": old_text, "message": f"Edited text on page {pi + 1}. Changes are not saved yet and can be undone."}
        result.update(self._op_summary(s, base))
        if note:
            result["note"] = note
        return _ok(result)

    def tool_add_text(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        page_no = _as_int(args, "page", minimum=1)
        pi = self._check_page(s, page_no)
        text = _clean_text(args.get("text"), "text")
        info = s.page_info(pi)
        W, H = float(info.width), float(info.height)
        page_type = info.kind
        if page_type == "scan" and not info.ocr_loaded:
            # Adding text does not force OCR, but recognizing existing content in advance helps automatic avoidance; stay fast and do not wait automatically.
            pass
        font_size = _as_float(args, "font_size", default=14.0, minimum=4.0, maximum=200.0)
        bold = bool(_as_bool(args, "bold")) if "bold" in args and args["bold"] is not None else False
        italic = bool(_as_bool(args, "italic")) if "italic" in args and args["italic"] is not None else False
        align = args.get("align", "left")
        if align not in ("left", "center", "right"):
            raise ToolError("Parameter align can only be left, center, or right")
        auto_fit = _as_bool(args, "auto_fit")
        wrap = _as_bool(args, "wrap")
        auto_fit = True if auto_fit is None else bool(auto_fit)
        wrap = True if wrap is None else bool(wrap)
        fallback_family = "msyh" if self.catalog.exists("msyh") else self.catalog.default_family(text)
        note: Optional[str] = None
        if "font_family" in args and args["font_family"] is not None:
            family = args["font_family"]
            if not isinstance(family, str) or not self.catalog.exists(family):
                raise ToolError(
                    f"Unknown font family {family!r}. Available families: {', '.join(f.key for f in self.catalog.family_list())}"
                )
            family, note = self._resolve_family(text, family, fallback_family)
        else:
            family = fallback_family
            fam = self.catalog.families.get(family)
            if fam is not None and not fam.cjk and has_cjk(text):
                family = "msyh" if self.catalog.exists("msyh") else self.catalog.default_family(text)
        color = _parse_color(args["color_hex"]) if args.get("color_hex") is not None else (31, 41, 55)

        # Text box size estimation (consistent with paint_text layout logic)
        path = self.catalog.path_for(family, bold, italic)
        try:
            font = pymupdf.Font(fontfile=path) if path else pymupdf.Font("helv")
        except Exception:
            font = pymupdf.Font("helv")
        margin_x = round(W * 0.08, 2)
        x = _as_float(args, "x_pt", default=margin_x) if args.get("x_pt") is not None else margin_x
        width = _as_float(args, "width_pt", default=W - 2 * x) if args.get("width_pt") is not None else W - 2 * x
        if width < 20:
            raise ToolError("width_pt cannot be less than 20 pt")
        text_w = max(10.0, width - 4.0)
        if wrap:
            lines = wrap_text(text, font, font_size, text_w)
        else:
            lines = text.split("\n") or [""]
        n_lines = max(1, len(lines))
        line_height = 0.0  # Leave it to the EditOp default of 1.25
        est_height = 4.0 + font_size * 1.16 + (n_lines - 1) * font_size * 1.25
        est_height = max(est_height, font_size * 1.35 + 4.0)

        position = args.get("position") or "below_content"
        if position not in ("below_content", "bottom", "top"):
            raise ToolError("Parameter position can only be below_content, bottom, or top")
        if args.get("y_pt") is None and position == "below_content" and page_type == "scan" and not info.ocr_loaded:
            # Before auto-avoiding existing content, OCR scanned pages that have not yet been OCR'd; recognition failure does not block adding
            try:
                self._ensure_ocr(pi)
                info = s.page_info(pi)
            except ToolError:
                pass
        if args.get("y_pt") is not None:
            y = _as_float(args, "y_pt")
        else:
            top_margin = round(H * 0.06, 2)
            if position == "top":
                y = top_margin
            elif position == "bottom":
                y = H - top_margin - est_height
            else:
                bottoms = []
                for b in s.page_blocks(pi):
                    vr = s.visual_rect(pi, b.rect)
                    bottoms.append(float(vr.y1))
                below = (max(bottoms) + 16.0) if bottoms else top_margin + round(H * 0.08, 2)
                y = below
                if y + est_height > H - top_margin:
                    # Doesn't fit below: try placing in the safe area at the bottom of the page
                    y = H - top_margin - est_height
        # Clamp to page bounds
        x = max(0.0, min(x, max(0.0, W - 20.0)))
        width = max(20.0, min(width, W - x))
        y = max(0.0, min(y, max(0.0, H - 5.0)))

        # visual rectangle -> rectangle in unrotated coordinate system
        corners = [
            s.unrotate_point(pi, pymupdf.Point(x, y)),
            s.unrotate_point(pi, pymupdf.Point(x + width, y)),
            s.unrotate_point(pi, pymupdf.Point(x + width, y + est_height)),
            s.unrotate_point(pi, pymupdf.Point(x, y + est_height)),
        ]
        urect = pymupdf.Rect(
            min(p.x for p in corners), min(p.y for p in corners), max(p.x for p in corners), max(p.y for p in corners)
        )
        ocr_scan = bool(info.ocr_loaded and info.blocks and info.blocks[0].kind == "scan")
        kind = "scan" if (info.kind == "scan" or ocr_scan) else "digital"
        op = s.make_new_op(
            pi,
            rect_tuple(urect),
            kind,
            text,
            family,
            font_size,
            color,
            bold=bold,
            italic=italic,
            align=align,
            auto_fit=auto_fit,
            wrap=wrap,
            bg_color=None,
        )
        self._focus_page(pi)
        s.upsert_op(op)
        self.window.selected_id = op.block_id
        self.window._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        self.window._set_status(f"AI Assistant added text on page {pi + 1} (Ctrl+Z to undo).")
        result = {
            "ok": True,
            "page": pi + 1,
            "message": f"Added text on page {pi + 1}. Changes are not saved yet and can be undone.",
            "rect_pt": [round(x, 2), round(y, 2), round(x + width, 2), round(y + est_height, 2)],
            "lines_estimated": n_lines,
        }
        result.update(self._op_summary(s, op))
        if note:
            result["note"] = note
        return _ok(result)

    def tool_delete_text(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        block_id = args.get("block_id")
        if not isinstance(block_id, str) or not block_id.strip():
            raise ToolError("Parameter block_id must be a non-empty string")
        pi, block = self._find_block(s, block_id)
        self._check_expected(s, block, args.get("expected_text"))
        op = s.op_for_block(block_id)
        old_text = op.new_text if op is not None else block.text
        self._focus_page(pi)
        s.delete_block(block_id)
        self.window.selected_id = None
        self.window._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        self.window._set_status(f"AI Assistant deleted text on page {pi + 1} (Ctrl+Z to undo).")
        return _ok(
            {
                "ok": True,
                "page": pi + 1,
                "block_id": block_id,
                "deleted_text": old_text,
                "message": f"Deleted text on page {pi + 1}. Changes are not saved yet and can be undone.",
                "dirty": bool(self.window._is_dirty()),
                "undo_available": bool(s.can_undo),
            }
        )

    # ------------------------------------------------------------------
    # Undo / Redo / Save
    # ------------------------------------------------------------------
    def _history_step(self, args: dict[str, Any], redo: bool) -> tuple[str, bool]:
        s = self._require_session()
        steps = _as_int(args, "steps", default=1, minimum=1, maximum=20)
        done = 0
        for _ in range(steps):
            ok = s.redo() if redo else s.undo()
            if not ok:
                break
            done += 1
        if self.window.add_mode:
            self.window._exit_add_mode()
        self.window._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        action = "Redo" if redo else "Undo"
        if done:
            self.window._set_status(f"AI Assistant {action} {done} changes.")
        return _ok(
            {
                "ok": True,
                "action": "redo" if redo else "undo",
                "steps_done": done,
                "steps_requested": steps,
                "ops_total": len(s.ops),
                "dirty": bool(self.window._is_dirty()),
                "undo_available": bool(s.can_undo),
                "redo_available": bool(s.can_redo),
                "message": f"{action} {done} steps." if done else f"No changes to {action}.",
            }
        )

    def tool_undo(self, args: dict[str, Any]) -> tuple[str, bool]:
        return self._history_step(args, redo=False)

    def tool_redo(self, args: dict[str, Any]) -> tuple[str, bool]:
        return self._history_step(args, redo=True)

    def tool_save_pdf(self, args: dict[str, Any]) -> tuple[str, bool]:
        s = self._require_session()
        output_path = args.get("output_path")
        if output_path is not None and not isinstance(output_path, str):
            raise ToolError("Parameter output_path must be a string")
        overwrite = _as_bool(args, "overwrite", ) if "overwrite" in args else False
        overwrite = bool(overwrite) if overwrite is not None else False
        src = os.path.abspath(s.path)
        if not output_path or not output_path.strip():
            base, _ = os.path.splitext(src)
            target = base + "_edited.pdf"
        else:
            raw = os.path.expanduser(output_path.strip())
            if not os.path.isabs(raw):
                raw = os.path.join(os.path.dirname(src), raw)
            target = os.path.abspath(raw)
            if not target.lower().endswith(".pdf"):
                target += ".pdf"
        if os.path.normcase(target) == os.path.normcase(src):
            raise ToolError("Cannot overwrite the original PDF file; please specify a new file name.")
        if os.path.isdir(target):
            raise ToolError("output_path is a folder; please provide a complete PDF file name.")
        parent = os.path.dirname(target) or "."
        if not os.path.isdir(parent):
            raise ToolError(f"Output directory does not exist: {parent}")
        if os.path.exists(target) and not overwrite:
            raise ToolError(
                f"Target file already exists: {target}. Choose another filename or pass overwrite=true to overwrite explicitly."
            )
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            s.export(target)
        finally:
            QApplication.restoreOverrideCursor()
        self.window._saved_signature = self.window._signature()
        self.window._update_title()
        self.window._update_actions()
        self.window._set_status(f"AI Assistant saved: {target}")
        return _ok(
            {
                "ok": True,
                "saved_path": target,
                "file_name": os.path.basename(target),
                "size_bytes": os.path.getsize(target) if os.path.exists(target) else 0,
                "message": f"Saved as: {target}. The original file was not modified.",
                "dirty": bool(self.window._is_dirty()),
            }
        )
