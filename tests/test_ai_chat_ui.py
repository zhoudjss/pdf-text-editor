"""Offline UI tests for the built-in AI chat panel (no connection to real OpenCode; all synthetic data)."""
from __future__ import annotations

import json
import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton
from PySide6.QtGui import QFont

from pdf_editor.ai.chat_panel import ChatPanel, EXAMPLES, ToolCard
from pdf_editor.ai.opencode_client import OpenCodeUnavailable, extract_url, find_opencode_cli
from pdf_editor.ui.theme import APP_QSS

APP = QApplication([])
APP.setStyle("Fusion")
_f = QFont("Microsoft YaHei UI")
_f.setPointSize(10)
APP.setFont(_f)
APP.setStyleSheet(APP_QSS)


def pump(sec: float = 0.05) -> None:
    end = time.time() + sec
    while time.time() < end:
        APP.processEvents()
        time.sleep(0.015)


def labels_of(widget) -> list[str]:
    return [l.text() for l in widget.findChildren(QLabel)]


def all_texts(widget) -> str:
    return "\n".join(labels_of(widget))


def main() -> None:
    panel = ChatPanel()
    panel.resize(410, 840)
    panel.show()
    pump(0.1)

    got = {k: [] for k in ("send", "stop", "new", "switch", "perm", "retry", "close")}
    panel.sendRequested.connect(lambda t: got["send"].append(t))
    panel.stopRequested.connect(lambda: got["stop"].append(True))
    panel.newSessionRequested.connect(lambda: got["new"].append(True))
    panel.sessionSwitchRequested.connect(lambda sid: got["switch"].append(sid))
    panel.permissionReplyRequested.connect(lambda rid, d: got["perm"].append((rid, d)))
    panel.reconnectRequested.connect(lambda: got["retry"].append(True))
    panel.closeRequested.connect(lambda: got["close"].append(True))

    # Initial / Connecting state
    assert panel.status_pill.text() == "未连接" and not panel.editor.isEnabled()
    panel.apply_state("connecting", "")
    assert panel.status_pill.text() == "连接中" and panel.banner.isVisible()
    assert "正在连接" in panel.banner_label.text() and not panel.btn_banner_retry.isVisible()

    # Ready and Info Display
    panel.on_info_changed(
        {"version": "2.5.1", "model": "测试模型（provider）", "mcp_status": "connected", "session_id": "s2", "title": "对话二"}
    )
    panel.apply_state("ready", "")
    pump(0.05)
    assert panel.status_pill.text() == "已连接" and not panel.banner.isVisible()
    assert panel.editor.isEnabled() and panel.btn_new.isEnabled() and panel.btn_send.isEnabled() is False
    assert "OpenCode 2.5.1" in panel.info_label.toolTip() and "测试模型" in panel.info_label.toolTip()

    # Tool disconnected warning and retry
    panel.on_info_changed({"version": "2.5.1", "model": "测试模型", "mcp_status": "failed", "session_id": "s2"})
    pump(0.05)
    assert panel.banner.isVisible() and panel.btn_banner_retry.isVisible() and "failed" in panel.banner_label.text()
    panel.btn_banner_retry.click()
    pump(0.05)
    assert got["retry"] == [True] and not panel.banner.isVisible()
    panel.on_info_changed({"version": "2.5.1", "model": "测试模型", "mcp_status": "connected", "session_id": "s2"})
    pump(0.05)
    assert not panel.banner.isVisible()

    # Sample fill and send
    panel._use_example(EXAMPLES[0])
    assert panel.editor.toPlainText() == EXAMPLES[0] and panel.btn_send.isEnabled()
    panel.btn_send.click()
    pump(0.05)
    assert got["send"] == [EXAMPLES[0]] and panel.editor.toPlainText() == "" and panel.btn_send.isEnabled() is False

    # Temporary error notification bar
    panel.on_error_occurred("测试错误提示")
    pump(0.05)
    assert panel.banner.isVisible() and panel._banner_kind == "error" and "测试错误提示" in panel.banner_label.text()
    panel.btn_banner_close.click()
    pump(0.05)
    assert not panel.banner.isVisible()

    # Conversation history and switching / New chat / Close
    panel.on_sessions_changed(
        [
            {"id": "s2", "title": "对话二", "updated": 2, "current": True},
            {"id": "s1", "title": "对话一", "updated": 1, "current": False},
        ]
    )
    pump(0.05)
    assert panel.history_combo.count() == 2 and panel.history_combo.currentIndex() == 0
    panel.history_combo.setCurrentIndex(1)
    panel._on_history_activated(1)
    pump(0.05)
    assert got["switch"] == ["s1"]
    panel.btn_new.click()
    panel.btn_close.click()
    pump(0.05)
    assert got["new"] == [True] and got["close"] == [True]

    # Message and tool cards (passed in chronological order: the API returns newest first)
    user_msg = {"id": "u1", "type": "user", "text": "把第 1 页的甲方改成新公司"}
    final_msg = {
        "id": "m1",
        "type": "assistant",
        "content": [{"type": "text", "text": "已完成 **修改**。\n\n- 第 1 页已更新"}],
    }
    tool_ok = {
        "id": "m3",
        "type": "assistant",
        "content": [
            {"type": "reasoning", "text": "想一想"},
            {
                "type": "tool",
                "id": "call_1",
                "name": "pdf_editor_live_edit_text",
                "state": {
                    "status": "completed",
                    "input": {"block_id": "p0-d001", "new_text": "甲方：新公司"},
                    "content": [{"type": "text", "text": '{"ok": true, "text": "甲方：新公司"}'}],
                },
            },
        ],
    }
    tool_fail = {
        "id": "m4",
        "type": "assistant",
        "content": [
            {
                "type": "tool",
                "id": "call_2",
                "name": "pdf_editor_live_save_pdf",
                "state": {
                    "status": "completed",
                    "input": {"output_path": "out.pdf"},
                    "content": [{"type": "text", "text": '{"ok": false, "error": "目标文件已存在"}'}],
                },
            }
        ],
    }
    idle = {"id": "i1", "type": "idle", "time": {"created": 1}}
    panel.on_messages_changed([idle, tool_fail, tool_ok, final_msg, user_msg])
    pump(0.1)
    assert panel.messages_layout.count() == 4
    assert not panel.empty_state.isVisible()
    cards = panel.findChildren(ToolCard)
    assert len(cards) == 2
    texts = all_texts(panel.content)
    assert "修改文字" in texts and "保存 PDF" in texts and "已完成" in texts and "失败" in texts
    assert "目标文件已存在" in texts  # Business failure summary
    # Expand / Collapse Details
    ok_card = cards[0]
    assert ok_card.toggle_btn is not None and ok_card.details_label is not None and not ok_card.details_label.isVisible()
    ok_card.toggle_btn.click()
    pump(0.05)
    assert ok_card.details_label.isVisible() and "参数" in ok_card.details_label.text() and "结果" in ok_card.details_label.text()
    assert ok_card.toggle_btn.text() == "收起"
    ok_card.toggle_btn.click()
    pump(0.05)
    assert not ok_card.details_label.isVisible() and ok_card.toggle_btn.text() == "详情"
    # User message text is plain text, not treated as rich text
    user_texts = [l.text() for l in panel.content.findChildren(QLabel) if l.objectName() == "UserText"]
    assert user_texts == ["把第 1 页的甲方改成新公司"]
    # Reasoning content is hidden by default
    assert "想一想" not in texts

    # Busy state / live text / Stop
    panel.on_busy_changed(True)
    pump(0.05)
    assert panel.busy_row.isVisible() and panel.btn_stop.isVisible() and not panel.btn_send.isEnabled()
    assert not panel.btn_new.isEnabled() and not panel.history_combo.isEnabled()
    panel.btn_stop.click()
    pump(0.05)
    assert got["stop"] == [True]
    panel.on_live_text_updated("m_live", "正在**修改**文字")
    pump(0.08)
    assert "m_live" in panel._live_widgets
    live_bubble, live_label = panel._live_widgets["m_live"]
    assert "正在" in live_label.text() and "修改" in live_label.text()
    count_before = panel.live_layout.count()
    panel.on_live_text_updated("m_live", "正在修改文字，马上完成。")
    pump(0.05)
    assert panel.live_layout.count() == count_before and "马上完成" in panel._live_widgets["m_live"][1].text()
    # IDs that are already complete history messages should no longer show a live bubble
    panel.on_live_text_updated("m1", "不应显示")
    pump(0.05)
    assert "m1" not in panel._live_widgets
    panel.on_busy_changed(False)
    pump(0.05)
    assert not panel.busy_row.isVisible() and not panel.btn_stop.isVisible()
    assert len(panel._live_widgets) == 0 and panel.btn_new.isEnabled() and panel.history_combo.isEnabled()
    # Send button becomes enabled again after typing text
    panel.editor.setPlainText("继续")
    pump(0.03)
    assert panel.btn_send.isEnabled()

    # Permission request card
    panel.on_permissions_changed(
        [{"id": "perm1", "action": "bash", "resources": "python build.py", "message": "请求执行命令"}]
    )
    pump(0.08)
    assert panel.permission_layout.count() == 1
    ptexts = all_texts(panel)
    assert "需要你的确认" in ptexts and "bash" in ptexts and "python build.py" in ptexts
    card = panel.permission_layout.itemAt(0).widget()
    buttons = {b.text(): b for b in card.findChildren(QPushButton)}
    assert set(buttons.keys()) == {"允许一次", "总是允许", "拒绝"}
    buttons["允许一次"].click()
    pump(0.05)
    assert got["perm"] == [("perm1", "once")]
    assert all(not b.isEnabled() for b in buttons.values())
    panel.on_permissions_changed([])
    pump(0.05)
    assert panel.permission_layout.count() == 0

    # Clear messages after a new conversation; empty state reappears
    panel.on_messages_changed([])
    pump(0.08)
    assert panel.empty_state.isVisible() and panel.messages_layout.count() == 0

    # Unavailable state on connection failure
    panel.on_busy_changed(False)
    panel.apply_state("unavailable", "未找到 OpenCode CLI（opencode）")
    pump(0.05)
    assert panel.status_pill.text() == "未连接" and not panel.editor.isEnabled() and not panel.btn_send.isEnabled()
    assert panel.banner.isVisible() and panel.btn_banner_retry.isVisible() and "未找到 OpenCode CLI" in panel.banner_label.text()
    got["retry"].clear()
    panel.btn_banner_retry.click()
    pump(0.05)
    assert got["retry"] == [True]
    panel.apply_state("error", "接口错误")
    pump(0.05)
    assert panel.status_pill.text() == "连接失败" and "接口错误" in panel.banner_label.text()

    # Pure client functions
    assert extract_url("http://127.0.0.1:28894\n") == "http://127.0.0.1:28894"
    assert extract_url("no url") is None
    old = os.environ.get("PDF_EDITOR_OPENCODE_CLI")
    os.environ["PDF_EDITOR_OPENCODE_CLI"] = os.path.join(tempfile_dir(), "definitely_missing_opencode.exe")
    try:
        try:
            find_opencode_cli()
            raise AssertionError("should raise")
        except OpenCodeUnavailable as exc:
            assert "不存在" in exc.message
    finally:
        if old is None:
            os.environ.pop("PDF_EDITOR_OPENCODE_CLI", None)
        else:
            os.environ["PDF_EDITOR_OPENCODE_CLI"] = old

    panel.close()
    pump(0.05)
    print("ALL AI CHAT UI TESTS PASSED")


def tempfile_dir() -> str:
    import tempfile

    return tempfile.gettempdir()


if __name__ == "__main__":
    main()
