"""MCP tool definitions exposed to OpenCode and instructions for the model."""
from __future__ import annotations

from typing import Any

INSTRUCTIONS = (
    "These tools operate on the PDF currently open in \"PDF Text Editor\". When the user asks to modify the current document, first call the document info or text block list tool to get the latest state, then use the edit/add/delete tools; do not directly modify the current PDF with shell or file tools. Changes are shown in real time and can be undone; unless the user explicitly asks to save, do not call the save tool. Saving defaults to saving as a new PDF and cannot overwrite the original file. Coordinates use the top-left origin of the final visual page, in pt."
)


def _obj(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


COLOR_SCHEMA = {
    "type": "string",
    "description": "Text color in #RRGGBB format, e.g. #1F2937 (dark gray-black) or #C81E1E (red).",
    "pattern": "^#[0-9A-Fa-f]{6}$",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_document_info",
        "description": (
            "Get an overview of the document currently open in PDF Text Editor: file name, page count, current page, page type for each page (digital text page digital / scanned image page scan), editable text block count per page, whether OCR is complete for scanned pages, modified count, unsaved status, and the currently selected text block (if any). Call this tool first before handling any request."
        ),
        "inputSchema": _obj({}),
    },
    {
        "name": "list_blocks",
        "description": (
            "List all currently editable text blocks on a page and their latest content. Returns block_id, current text, original text (if modified), type, whether modified/added, font size and family, color, OCR confidence, and visual coordinates rect=[x0,y0,x1,y1] (in pt, origin at the top-left of the final displayed page). Use the block_id returned here when editing or deleting text afterward. Use query to filter by substring (case-insensitive). If the page is a scanned page not yet OCR'd, this tool will automatically run OCR first (may take a few seconds) and return the recognized text blocks when done."
        ),
        "inputSchema": _obj(
            {
                "page": {"type": "integer", "minimum": 1, "description": "Page number, starting from 1."},
                "query": {"type": "string", "description": "Optional. Return only text blocks whose current text contains this substring (case-insensitive)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "description": "Maximum number of results to return, default 200."},
            },
            ["page"],
        ),
    },
    {
        "name": "search_text",
        "description": (
            "Search text blocks by substring in the current document (case-insensitive), returning the matching page number, block_id, and current text. When page is specified, search that page (scanned pages not yet OCR'd will be OCR'd first automatically); when page is not specified, search all digital pages and OCR'd scanned pages, skipping scanned pages not yet OCR'd. Useful when the user only remembers the content but not which page it is on."
        ),
        "inputSchema": _obj(
            {
                "query": {"type": "string", "minLength": 1, "description": "Text fragment to search for."},
                "page": {"type": "integer", "minimum": 1, "description": "Optional. Search only this page."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Maximum number of results to return, default 30."},
            },
            ["query"],
        ),
    },
    {
        "name": "ocr_page",
        "description": (
            "Ensure a scanned image page has completed offline OCR text recognition and wait for recognition to finish; once done, use list_blocks to view the text blocks. For pages that are already digital text pages or have completed OCR, returns the current state directly."
        ),
        "inputSchema": _obj(
            {"page": {"type": "integer", "minimum": 1, "description": "Page number, starting from 1."}},
            ["page"],
        ),
    },
    {
        "name": "edit_text",
        "description": (
            "Replace the content of an existing text block with new_text. block_id comes from list_blocks / search_text / add_text. By default it automatically keeps the original text's font (digital pages reuse the embedded font or match a system font with the same name; scanned pages automatically do visual font matching), font size, color, baseline position, and alignment; pass other style parameters only when needed. Changes take effect in real time and can be undone, but are not saved automatically. If the current content does not match expected_text, a conflict error is returned; in that case, review the text block again. To delete text, use delete_text instead."
        ),
        "inputSchema": _obj(
            {
                "block_id": {"type": "string", "description": "ID of the text block to modify."},
                "new_text": {"type": "string", "minLength": 1, "description": "New replacement text; may contain newline characters \n. Cannot be empty."},
                "expected_text": {"type": "string", "description": "Optional. Expected current text, used to detect whether it has been changed by the user or another operation."},
                "font_family": {
                    "type": "string",
                    "description": "Optional. Font family key, e.g. msyh (Microsoft YaHei), simsun (SimSun), simhei (SimHei), kaiti (KaiTi), fangsong (FangSong), dengxian (DengXian), arial, times, calibri, cambria, consolas, segoeui, georgia, verdana. Text containing Chinese characters must use a Chinese font.",
                },
                "font_size": {"type": "number", "minimum": 4, "maximum": 200, "description": "Optional. Font size (pt)."},
                "color_hex": COLOR_SCHEMA,
                "bold": {"type": "boolean", "description": "Optional. Whether bold."},
                "italic": {"type": "boolean", "description": "Optional. Whether italic."},
                "align": {"type": "string", "enum": ["left", "center", "right"], "description": "Optional. Alignment (in-place replacement on digital pages keeps the original starting position)."},
                "auto_fit": {"type": "boolean", "description": "Optional. Whether to automatically shrink the font size when text is too long or exceeds the area; defaults to the original setting (true)."},
                "wrap": {"type": "boolean", "description": "Optional. Whether to automatically wrap text within the text block width; existing text blocks on digital pages do not wrap by default, while on scanned pages this can be set to true."},
            },
            ["block_id", "new_text"],
        ),
    },
    {
        "name": "add_text",
        "description": (
            "Add a text box (vector text, supported on both digital and scanned pages) to the specified page of the current PDF. Returns the new text block's block_id, which can then be fine-tuned with edit_text. Position uses final visual page coordinates (pt, top-left origin): x_pt/y_pt is the top-left corner of the text box, width_pt is the width. When only page and text are passed, it is automatically placed in blank space below existing content on that page (default width 84% of page width, font size 14pt); you can also explicitly pass x_pt, y_pt, width_pt, and decide the position based on the page dimensions returned by list_blocks and the coordinates of existing text blocks."
        ),
        "inputSchema": _obj(
            {
                "page": {"type": "integer", "minimum": 1, "description": "Page number, starting from 1."},
                "text": {"type": "string", "minLength": 1, "description": "Text to add; may contain newline characters \n."},
                "x_pt": {"type": "number", "description": "Optional. Distance from the text box's left edge to the page's left edge (pt)."},
                "y_pt": {"type": "number", "description": "Optional. Distance from the text box's top edge to the page's top edge (pt)."},
                "width_pt": {"type": "number", "minimum": 20, "description": "Optional. Text box width (pt)."},
                "position": {
                    "type": "string",
                    "enum": ["below_content", "bottom", "top"],
                    "description": "Optional. Placement strategy when y_pt is not passed: below_content (default, blank space below existing content), bottom (bottom of page), top (top of page).",
                },
                "font_family": {"type": "string", "description": "Optional. Font family key, default msyh (Microsoft YaHei); for English, arial, times, etc. can be used."},
                "font_size": {"type": "number", "minimum": 4, "maximum": 200, "description": "Optional. Font size (pt), default 14."},
                "color_hex": COLOR_SCHEMA,
                "bold": {"type": "boolean", "description": "Optional. Whether bold, default false."},
                "italic": {"type": "boolean", "description": "Optional. Whether italic, default false."},
                "align": {"type": "string", "enum": ["left", "center", "right"], "description": "Optional. Alignment, default left."},
                "auto_fit": {"type": "boolean", "description": "Optional. Whether to automatically shrink the font size when the text box doesn't fit, default true."},
                "wrap": {"type": "boolean", "description": "Optional. Whether to automatically wrap text within the text box width, default true."},
            },
            ["page", "text"],
        ),
    },
    {
        "name": "delete_text",
        "description": (
            "Delete the text of the specified text block: for digital pages the old text layer is cleared, for scanned pages the paper background at that spot is repaired; added text boxes are removed directly. The operation can be undone and is not saved automatically. expected_text can be passed for conflict checking."
        ),
        "inputSchema": _obj(
            {
                "block_id": {"type": "string", "description": "ID of the text block to delete."},
                "expected_text": {"type": "string", "description": "Optional. Expected current text; returns a conflict error if it doesn't match."},
            },
            ["block_id"],
        ),
    },
    {
        "name": "undo",
        "description": "Undo the most recent changes in the editor (including manual changes made by the user), returning the number of steps undone and whether further undo/redo is available.",
        "inputSchema": _obj(
            {"steps": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Number of steps to undo, default 1."}}
        ),
    },
    {
        "name": "redo",
        "description": "Redo previously undone changes, returning the number of steps redone and whether further undo/redo is available.",
        "inputSchema": _obj(
            {"steps": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Number of steps to redo, default 1."}}
        ),
    },
    {
        "name": "save_pdf",
        "description": (
            "Export the current modified result to a new PDF file. Call only when the user explicitly asks to save. When output_path is not passed, it defaults to \"originalfilename_edited.pdf\" in the same directory as the original PDF; relative paths are resolved against the original PDF's directory. The original PDF cannot be overwritten; if the target file already exists, overwrite=true must be explicitly passed to overwrite it."
        ),
        "inputSchema": _obj(
            {
                "output_path": {"type": "string", "description": "Optional. Save path (absolute path, or a path relative to the original PDF's directory); must end with .pdf."},
                "overwrite": {"type": "boolean", "description": "Optional. Whether to allow overwriting when the target file already exists, default false."},
            }
        ),
    },
]

TOOL_NAMES = [t["name"] for t in TOOLS]
