"""Offline tests for built-in AI tools: MCP protocol, PDF tool calls, permissions/config, chat panel layout, and on-demand OCR recognition."""
from __future__ import annotations

import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DATA_DIR = os.path.join(tempfile.gettempdir(), "pdf_editor_ai_tool_tests")
if os.path.isdir(DATA_DIR):
    shutil.rmtree(DATA_DIR, ignore_errors=True)
os.environ["PDF_EDITOR_DATA_DIR"] = DATA_DIR

import pymupdf
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont

from pdf_editor.ai import workspace
from pdf_editor.ui.main_window import MainWindow
from pdf_editor.ui.theme import APP_QSS

APP = QApplication([])
APP.setStyle("Fusion")
_f = QFont("Microsoft YaHei UI")
_f.setPointSize(10)
APP.setFont(_f)
APP.setStyleSheet(APP_QSS)

SAMPLES = os.path.join(ROOT, "samples")


def pump(seconds: float = 0.1) -> None:
    end = time.time() + seconds
    while time.time() < end:
        APP.processEvents()
        time.sleep(0.02)


class Bridge:
    def __init__(self, port: int, token: str) -> None:
        self.base = f"http://127.0.0.1:{port}"
        self.token = token

    def raw(self, method: str, path: str, payload=None, token: str | None = None, timeout: float = 20):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"}
        if token is not False:
            headers["Authorization"] = f"Bearer {self.token if token is None else token}"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                body = json.loads(raw) if raw else None
            except Exception:
                body = raw.decode("utf-8", "replace")
            return e.code, body

    def rpc(self, method: str, params=None, req_id: int = 1):
        """While the main thread pumps events, a background thread sends HTTP requests to avoid blocking Qt tool slots."""
        q: "queue.Queue" = queue.Queue()

        def worker():
            try:
                q.put(self.raw("POST", "/mcp", {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}, timeout=110))
            except Exception as exc:  # pragma: no cover
                q.put((-1, str(exc)))

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        end = time.time() + 100
        while time.time() < end:
            APP.processEvents()
            try:
                return q.get_nowait()
            except queue.Empty:
                time.sleep(0.015)
        raise TimeoutError(f"MCP 请求超时：{method}")

    def tool(self, name: str, args: dict | None = None):
        status, body = self.rpc("tools/call", {"name": name, "arguments": args or {}})
        assert status == 200, (status, body)
        result = body["result"]
        text = result["content"][0]["text"]
        return json.loads(text), bool(result.get("isError", False))


def new_window(tmp_work: str) -> tuple[MainWindow, Bridge]:
    w = MainWindow()
    w.resize(1400, 880)
    w.show()
    pump(0.3)
    state = json.load(open(os.path.join(DATA_DIR, "state.json"), encoding="utf-8"))
    bridge = Bridge(state["mcp_port"], state["mcp_token"])
    return w, bridge


def main() -> None:
    work = os.path.join(tempfile.gettempdir(), "pdf_editor_ai_tool_work")
    if os.path.isdir(work):
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)
    pdf_copy = os.path.join(work, "electronic.pdf")
    shutil.copy2(os.path.join(SAMPLES, "electronic_zh.pdf"), pdf_copy)

    w, bridge = new_window(work)
    state = workspace.load_state()
    cfg = json.load(open(os.path.join(w.ai_workspace_dir, "opencode.json"), encoding="utf-8"))
    server = cfg["mcp"]["servers"]["pdf_editor_live"]
    assert cfg["mcp"]["servers"]["pdf_editor_live"]["type"] == "remote" and server["oauth"] is False
    assert f":{state['mcp_port']}/mcp" in server["url"]
    assert state["mcp_port"] == w._mcp_port
    assert any(p.get("action") == "pdf_editor_live_*" and p.get("effect") == "allow" for p in cfg["permissions"])
    assert os.path.exists(os.path.join(w.ai_workspace_dir, "AGENTS.md"))

    # Health check, authentication, and MCP handshake
    s, health = bridge.raw("GET", "/health", token=False)
    assert s == 200 and health["ok"] and health["tools"] >= 10
    s, _ = bridge.raw("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, token="bad-token")
    assert s == 401
    s, init = bridge.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
    assert s == 200 and init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["serverInfo"]["name"] == "pdf-editor-live"
    assert "currently open" in init["result"]["instructions"]
    s, _notif = bridge.raw("POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert s == 202
    s, probe = bridge.rpc("server/discover")
    assert probe["error"]["code"] == -32601
    s, listed = bridge.rpc("tools/list")
    names = [t["name"] for t in listed["result"]["tools"]]
    for expected in ("get_document_info", "list_blocks", "search_text", "ocr_page", "edit_text", "add_text", "delete_text", "undo", "redo", "save_pdf"):
        assert expected in names, expected
    for t in listed["result"]["tools"]:
        assert t["inputSchema"]["type"] == "object"
    s, unknown = bridge.rpc("tools/call", {"name": "no_such_tool", "arguments": {}})
    assert "error" in unknown

    # When no document is open
    data, is_err = bridge.tool("get_document_info")
    assert is_err and data["ok"] is False and "No PDF is currently open" in data["error"]

    # Open Digital Version
    assert w.load_pdf(pdf_copy)
    pump(0.3)
    data, is_err = bridge.tool("get_document_info")
    assert not is_err and data["page_count"] == 2 and data["pages"][0]["type"] == "digital" and data["dirty"] is False
    data, is_err = bridge.tool("list_blocks", {"page": 1, "query": "甲方"})
    assert not is_err and data["total_matched"] == 1 and data["blocks"][0]["text"] == "甲方：星河科技有限公司"
    blk = data["blocks"][0]
    assert blk["block_id"] == "p0-d001" and len(blk["rect"]) == 4 and blk["font_family"] == "msyh"
    data, is_err = bridge.tool("search_text", {"query": "星河"})
    assert not is_err and data["returned"] >= 1 and data["matches"][0]["page"] == 1
    data, is_err = bridge.tool("list_blocks", {"page": 99})
    assert is_err and "Page out of range" in data["error"]

    # Modify text + expected_text conflict + style override
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "甲方：北京星河数字科技有限公司", "expected_text": "甲方：星河科技有限公司"})
    assert not is_err and data["ok"] and data["dirty"] is True and data["undo_available"] is True
    assert data["font_family"] == "msyh" and data["text"] == "甲方：北京星河数字科技有限公司"
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "不应生效", "expected_text": "过期文字"})
    assert is_err and "does not match" in data["error"] and w.session.op_for_block("p0-d001").new_text == "甲方：北京星河数字科技有限公司"
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "甲方：红色粗体测试", "color_hex": "#C81E1E", "font_size": 13.5, "bold": True})
    assert not is_err and data["color"] == "#C81E1E" and abs(data["font_size"] - 13.5) < 1e-6 and "bold" in data["font"].lower()
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "x", "font_family": "no_such_font"})
    assert is_err and "Unknown font family" in data["error"]
    # When Chinese text uses an English font, automatically switch back to a Chinese font and show a prompt
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "甲方：中文字体保护", "font_family": "arial"})
    assert not is_err and data["font_family"] == "msyh" and "Chinese glyphs" in data.get("note", "")
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "   "})
    assert is_err

    # Add text, edit added block, delete added block
    data, is_err = bridge.tool("add_text", {"page": 1, "text": "AI 新增的一行文字", "x_pt": 72, "y_pt": 600, "width_pt": 320, "font_size": 15, "color_hex": "#1D4ED8"})
    assert not is_err and data["ok"] and data["is_new"] is True and data["page"] == 1
    add_id = data["block_id"]
    assert len(data["rect_pt"]) == 4 and data["rect_pt"][0] == 72
    data, is_err = bridge.tool("edit_text", {"block_id": add_id, "new_text": "AI 新增并修改的文字"})
    assert not is_err and data["text"] == "AI 新增并修改的文字" and data["is_new"] is True
    data, is_err = bridge.tool("list_blocks", {"page": 1, "query": "AI 新增"})
    assert not is_err and data["total_matched"] == 1 and data["blocks"][0]["block_id"] == add_id and data["blocks"][0]["edited"] is True
    data, is_err = bridge.tool("search_text", {"query": "AI 新增并修改"})
    assert not is_err and data["returned"] == 1 and data["matches"][0]["page"] == 1

    # Auto placement: should compute a valid rectangle when no coordinates are given
    data, is_err = bridge.tool("add_text", {"page": 2, "text": "自动放置的页尾文字"})
    assert not is_err and data["ok"] and data["page"] == 2 and data["rect_pt"][0] >= 0
    auto_id = data["block_id"]
    assert w.current_page == 1  # The tool switches the canvas to the page where the change occurred
    data, is_err = bridge.tool("delete_text", {"block_id": auto_id})
    assert not is_err and data["ok"]

    # Delete existing text (leave blank); it remains in the list with a hint that it can be edited and restored
    data, is_err = bridge.tool("delete_text", {"block_id": "p0-d001", "expected_text": "甲方：中文字体保护"})
    assert not is_err and data["ok"] and data["dirty"] is True
    data, is_err = bridge.tool("list_blocks", {"page": 1, "query": "p0-d001"})
    # The block has been deleted and its text is now empty; it should not match a query
    assert not is_err and data["total_matched"] == 0
    data, is_err = bridge.tool("list_blocks", {"page": 1})
    deleted_item = next(b for b in data["blocks"] if b["block_id"] == "p0-d001")
    assert deleted_item["text"] == "" and deleted_item["edited"] is True and "deleted" in deleted_item.get("note", "").lower()
    data, is_err = bridge.tool("edit_text", {"block_id": "p0-d001", "new_text": "甲方：恢复文字", "expected_text": ""})
    assert not is_err and data["text"] == "甲方：恢复文字"

    # Undo / Redo: first undo the restore operation (back to deleted state), then redo it
    data, is_err = bridge.tool("undo", {"steps": 1})
    assert not is_err and data["action"] == "undo" and data["steps_done"] == 1 and data["redo_available"] is True
    data, is_err = bridge.tool("redo", {"steps": 1})
    assert not is_err and data["steps_done"] == 1 and data["undo_available"] is True
    data, is_err = bridge.tool("list_blocks", {"page": 1})
    restored = next(b for b in data["blocks"] if b["block_id"] == "p0-d001")
    assert restored["text"] == "甲方：恢复文字", restored
    pump(0.1)

    # Save protection and Save As
    default_out = os.path.join(work, "electronic_edited.pdf")
    data, is_err = bridge.tool("save_pdf", {})
    assert not is_err and data["saved_path"] == default_out and os.path.exists(default_out) and data["dirty"] is False
    saved_text = pymupdf.open(default_out)[0].get_text().replace("\xa0", " ")
    assert "甲方：恢复文字" in saved_text
    data, is_err = bridge.tool("save_pdf", {})
    assert is_err and "already exists" in data["error"]
    data, is_err = bridge.tool("save_pdf", {"overwrite": True})
    assert not is_err and data["ok"]
    data, is_err = bridge.tool("save_pdf", {"output_path": pdf_copy, "overwrite": True})
    assert is_err and "Cannot overwrite the original PDF" in data["error"]
    data, is_err = bridge.tool("save_pdf", {"output_path": "no_such_dir/out.pdf"})
    assert is_err and "Output directory does not exist" in data["error"]
    sub = os.path.join(work, "sub")
    os.makedirs(sub, exist_ok=True)
    data, is_err = bridge.tool("save_pdf", {"output_path": "sub/relative_out.pdf"})
    assert not is_err and os.path.exists(os.path.join(sub, "relative_out.pdf"))
    # The original file remains unchanged
    assert "甲方：星河科技有限公司" in pymupdf.open(pdf_copy)[0].get_text().replace("\xa0", " ")

    # Expand / collapse chat panel (no real OpenCode connection; tests layout and width adaptation only)
    w._ensure_chat_worker = lambda: None  # type: ignore[method-assign]
    pump(0.1)
    z_before = w.zoom
    w.btn_add.setChecked(False)
    w.btn_chat.setChecked(True)
    pump(0.5)
    assert w.chat_panel.isVisible() and w.chat_panel.width() >= 380, w.chat_panel.width()
    assert w.zoom < z_before + 1e-6 and w.scroll.viewport().width() < 650
    w.btn_chat.setChecked(False)
    pump(0.5)
    assert not w.chat_panel.isVisible() and w.zoom > 0.9
    w._saved_signature = w._signature()
    w.close()
    pump(0.3)

    # ---------- Scanned Pages: On-demand OCR + Scanned Text Tools ----------
    scan_copy = os.path.join(work, "scan.pdf")
    shutil.copy2(os.path.join(SAMPLES, "scan_zh.pdf"), scan_copy)
    w2, bridge2 = new_window(work)
    assert w2.load_pdf(scan_copy)
    pump(0.2)
    data, is_err = bridge2.tool("get_document_info")
    assert not is_err and data["pages"][0]["type"] == "scan" and data["pages"][0]["ocr_loaded"] is False
    # list_blocks should automatically perform OCR within the tool call (nested event loop)
    data, is_err = bridge2.tool("list_blocks", {"page": 1, "query": "重要提示", "limit": 5})
    assert not is_err and data["ok"] and data["total_matched"] >= 1 and data["ocr_loaded"] is True, data
    red = data["blocks"][0]
    assert red["kind"] == "scan" and "ocr_confidence" in red
    data, is_err = bridge2.tool("edit_text", {"block_id": red["block_id"], "new_text": "重要提示：请将金额填写为人民币捌万元整。"})
    assert not is_err and data["ok"] and data["kind"] == "scan" and data["font_family"] == "kaiti", data
    assert "捌万元整" in data["text"]
    data, is_err = bridge2.tool("ocr_page", {"page": 1})
    assert not is_err and data["ocr_loaded"] is True and data["blocks_count"] >= 8
    out2 = os.path.join(work, "scan_ai_out.pdf")
    data, is_err = bridge2.tool("save_pdf", {"output_path": out2})
    assert not is_err and os.path.exists(out2)
    txt2 = pymupdf.open(out2)[0].get_text()
    assert "人民币捌万元整" in txt2 and "人民币伍万元整" not in txt2
    w2._saved_signature = w2._signature()
    w2.close()
    pump(0.3)
    print("ALL AI TOOL TESTS PASSED")


if __name__ == "__main__":
    main()
