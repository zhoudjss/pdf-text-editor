"""Built-in AI assistant chat panel (PySide6): modify the current PDF using natural language."""
from __future__ import annotations
from ..i18n import trf

import json
from typing import Any, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

TOOL_LABELS = {
    "get_document_info": trf("查看文档信息"),
    "list_blocks": trf("查看页面文字"),
    "search_text": trf("搜索文字"),
    "ocr_page": trf("OCR 识别页面"),
    "edit_text": trf("修改文字"),
    "add_text": trf("新增文字"),
    "delete_text": trf("删除文字"),
    "undo": trf("撤销修改"),
    "redo": trf("重做修改"),
    "save_pdf": trf("保存 PDF"),
}
PREFIX = "pdf_editor_live_"

EXAMPLES = [
    trf("把第 1 页的标题改成「新标题」"),
    trf("在文档末尾添加一行：本页仅供内部使用"),
    trf("把选中的文字改成「新的内容」"),
    trf("保存为 edited.pdf"),
]


def _short(text: Any, limit: int = 60) -> str:
    s = str(text if text is not None else "").replace("\r", " ").replace("\n", " ⏎ ").strip()
    s = " ".join(s.split())
    if len(s) > limit:
        return s[: limit - 1] + "…"
    return s


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


def _markdown_to_html(text: str) -> str:
    doc = QTextDocument()
    doc.setDocumentMargin(0)
    try:
        doc.setMarkdown(text or "")
    except Exception:
        return f"<p>{_escape_html(text or '')}</p>"
    return doc.toHtml()


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br>")
    )


def _format_json(obj: Any, limit: int = 1800) -> str:
    try:
        text = json.dumps(obj, ensure_ascii=False, indent=2)
    except Exception:
        text = str(obj)
    if len(text) > limit:
        text = text[:limit] + trf("\n…（内容过长，已截断）")
    return text


class ChatInput(QPlainTextEdit):
    submitRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatInput")
        self.setPlaceholderText(trf("描述你想怎么改，例如：把第 1 页的甲方改成……"))
        self.setMinimumHeight(66)
        self.setMaximumHeight(104)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (mods & Qt.KeyboardModifier.ShiftModifier):
            event.accept()
            self.submitRequested.emit()
            return
        super().keyPressEvent(event)


class ToolCard(QFrame):
    """Display one tool call (argument summary, status, expandable details)."""

    def __init__(self, part: dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ToolCard")
        self.setMaximumWidth(366)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        raw_name = str(part.get("name") or "tool")
        bare = raw_name[len(PREFIX):] if raw_name.startswith(PREFIX) else raw_name
        status = str(state.get("status") or "running")
        args: dict[str, Any] = {}
        input_val = state.get("input")
        if isinstance(input_val, dict):
            args = input_val
        elif isinstance(input_val, str) and input_val.strip():
            try:
                parsed = json.loads(input_val)
                if isinstance(parsed, dict):
                    args = parsed
            except Exception:
                args = {"input": input_val}
        output_texts: list[str] = []
        content = state.get("content")
        if isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "text":
                    output_texts.append(str(c.get("text") or ""))
        output_text = "\n".join(t for t in output_texts if t)
        error_val = state.get("error")
        if error_val:
            if isinstance(error_val, dict):
                err_text = str(error_val.get("message") or error_val.get("error") or json.dumps(error_val, ensure_ascii=False))
            else:
                err_text = str(error_val)
            if err_text and err_text not in output_text:
                output_text = (output_text + "\n" + err_text).strip()
        # This app's tools use {"ok": false} to indicate business failure
        tool_failed = False
        parsed_output: Any = None
        if output_text and output_text.lstrip().startswith("{"):
            try:
                parsed_output = json.loads(output_text)
                if isinstance(parsed_output, dict) and parsed_output.get("ok") is False:
                    tool_failed = True
            except Exception:
                parsed_output = None
        if status == "completed" and tool_failed:
            status = "error"

        if status == "error":
            status_text, color = trf("✕ 失败"), "#B91C1C"
        elif status == "completed":
            status_text, color = trf("✓ 完成"), "#047857"
        elif status == "running":
            status_text, color = trf("… 执行中"), "#B45309"
        else:
            status_text, color = trf("… 准备中"), "#B45309"

        display = TOOL_LABELS.get(bare, raw_name)
        summary = self._make_summary(bare, args, parsed_output if parsed_output is not None else output_text, status == "error")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        title = QLabel(display)
        title.setObjectName("ToolTitle")
        title.setToolTip(raw_name)
        top.addWidget(title)
        top.addStretch(1)
        st = QLabel(status_text)
        st.setStyleSheet(f"color: {color}; font-size: 11px; font-weight: 600; background: transparent;")
        top.addWidget(st)
        details_parts = []
        if args:
            details_parts.append(trf("参数：\n") + _format_json(args))
        if output_text:
            details_parts.append(trf("结果：\n") + (output_text[:1800] + (trf("\n…（内容过长，已截断）") if len(output_text) > 1800 else "")))
        details_text = "\n\n".join(details_parts)
        self.toggle_btn: Optional[QToolButton] = None
        if details_text:
            self.toggle_btn = QToolButton()
            self.toggle_btn.setObjectName("ToolToggle")
            self.toggle_btn.setText(trf("详情"))
            self.toggle_btn.setCheckable(True)
            self.toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            top.addWidget(self.toggle_btn)
        lay.addLayout(top)
        if summary:
            sl = QLabel(summary)
            sl.setObjectName("ToolSummary")
            sl.setWordWrap(True)
            lay.addWidget(sl)
        self.details_label: Optional[QLabel] = None
        if details_text:
            self.details_label = QLabel(details_text)
            self.details_label.setObjectName("ToolDetails")
            self.details_label.setWordWrap(True)
            self.details_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.details_label.setVisible(False)
            lay.addWidget(self.details_label)
            if self.toggle_btn is not None:
                self.toggle_btn.toggled.connect(self._toggle_details)

    def _toggle_details(self, checked: bool) -> None:
        if self.details_label is not None:
            self.details_label.setVisible(checked)
        if self.toggle_btn is not None:
            self.toggle_btn.setText(trf("收起") if checked else trf("详情"))

    @staticmethod
    def _make_summary(name: str, args: dict[str, Any], output: Any, failed: bool) -> str:
        if failed:
            if isinstance(output, dict):
                err = output.get("error") or output.get("message")
                if err:
                    return trf("失败：") + _short(err, 70)
            if isinstance(output, str) and output.strip():
                # Take the last line / short portion
                return trf("失败：") + _short(output, 70)
            return trf("工具执行失败")
        if name == "list_blocks":
            parts = [trf(f"第 {args.get('page', '?')} 页")]
            if args.get("query"):
                parts.append(trf(f"筛选「{_short(args.get('query'), 18)}」"))
            return "，".join(parts)
        if name == "search_text":
            return trf(f"搜索「{_short(args.get('query'), 26)}」")
        if name == "edit_text":
            return trf("改为：") + _short(args.get("new_text"), 46)
        if name == "add_text":
            return trf(f"第 {args.get('page', '?')} 页：") + _short(args.get("text"), 42)
        if name == "delete_text":
            return trf(f"删除文字块 {_short(args.get('block_id'), 24)}")
        if name == "ocr_page":
            return trf(f"识别第 {args.get('page', '?')} 页")
        if name == "save_pdf":
            return trf("保存到 ") + _short(args.get("output_path") or trf("原文件同目录（_已编辑.pdf）"), 44)
        if name in ("undo", "redo"):
            return trf(f"{'撤销' if name == 'undo' else '重做'} {args.get('steps', 1)} 步")
        if name == "get_document_info":
            return trf("读取当前 PDF 状态")
        if not args:
            return ""
        bits = []
        for k, v in list(args.items())[:3]:
            bits.append(f"{k}={_short(v, 24) if not isinstance(v, (dict, list)) else '…'}")
        return "，".join(bits)


class ChatPanel(QFrame):
    sendRequested = Signal(str)
    stopRequested = Signal()
    newSessionRequested = Signal()
    sessionSwitchRequested = Signal(str)
    permissionReplyRequested = Signal(str, str)
    setModelRequested = Signal(object)
    reconnectRequested = Signal()
    closeRequested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatPanel")
        self.setMinimumWidth(340)
        self._state = "idle"
        self._busy = False
        self._info: dict[str, Any] = {}
        self._messages: list[dict[str, Any]] = []
        self._live_texts: dict[str, str] = {}
        self._live_widgets: dict[str, tuple[QFrame, QLabel]] = {}
        self._permissions: list[dict[str, Any]] = []
        self._sessions: list[dict[str, Any]] = []
        self._models: list[dict[str, Any]] = []
        self._current_model: Optional[dict[str, Any]] = None
        self._model_syncing = False
        self._dot_count = 0
        self._banner_kind = ""
        self._build_ui()
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(450)
        self._busy_timer.timeout.connect(self._tick_busy)
        self._banner_timer = QTimer(self)
        self._banner_timer.setSingleShot(True)
        self._banner_timer.timeout.connect(self._on_banner_timeout)
        self.apply_state("idle", "")

    # ==================================================================
    # UI Construction
    # ==================================================================
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        root.addWidget(self._build_scroll(), 1)
        root.addWidget(self._build_footer())

    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("ChatHeader")
        hl = QVBoxLayout(header)
        hl.setContentsMargins(14, 10, 10, 9)
        hl.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        title = QLabel(trf("AI 助手"))
        title.setObjectName("ChatTitle")
        row.addWidget(title)
        self.status_pill = QLabel(trf("连接中"))
        self.status_pill.setObjectName("PillAmber")
        row.addWidget(self.status_pill)
        row.addStretch(1)
        self.btn_new = QPushButton(trf("新对话"))
        self.btn_new.setProperty("variant", "ghost")
        self.btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_new.setToolTip(trf("新建一个对话（当前对话仍保留在历史中）"))
        self.btn_new.setStyleSheet("padding: 4px 8px; font-size: 12px;")
        self.btn_new.clicked.connect(self._on_new_clicked)
        row.addWidget(self.btn_new)
        self.btn_close = QPushButton("×")
        self.btn_close.setProperty("variant", "ghost")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setFixedSize(28, 26)
        self.btn_close.setToolTip(trf("收起 AI 助手"))
        self.btn_close.setStyleSheet("padding: 0; font-size: 17px; font-weight: 500;")
        self.btn_close.clicked.connect(lambda: self.closeRequested.emit())
        row.addWidget(self.btn_close)
        hl.addLayout(row)

        self.history_combo = QComboBox()
        self.history_combo.setObjectName("ChatHistoryCombo")
        self.history_combo.setMaxVisibleItems(14)
        self.history_combo.setToolTip(trf("切换历史对话"))
        self.history_combo.addItem(trf("历史对话"), None)
        self.history_combo.activated.connect(self._on_history_activated)
        hl.addWidget(self.history_combo)

        model_row = QHBoxLayout()
        model_row.setSpacing(6)
        model_lbl = QLabel(trf("模型"))
        model_lbl.setObjectName("ChatInfo")
        model_row.addWidget(model_lbl)
        self.model_combo = QComboBox()
        self.model_combo.setMaxVisibleItems(18)
        self.model_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(14)
        self.model_combo.setToolTip(trf("选择 AI 助手使用的模型（切换后自动保存）"))
        self.model_combo.addItem(trf("跟随 OpenCode 默认"), None)
        self.model_combo.activated.connect(self._on_model_activated)
        model_row.addWidget(self.model_combo, 1)
        self.variant_combo = QComboBox()
        self.variant_combo.setFixedWidth(82)
        self.variant_combo.setToolTip(trf("模型推理强度变体（取决于模型支持）"))
        self.variant_combo.addItem(trf("默认"), "")
        self.variant_combo.activated.connect(self._on_variant_activated)
        model_row.addWidget(self.variant_combo)
        hl.addLayout(model_row)

        self.info_label = QLabel(trf("正在发现本机 OpenCode…"))
        self.info_label.setObjectName("ChatInfo")
        self.info_label.setMinimumWidth(0)
        self.info_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        hl.addWidget(self.info_label)
        return header

    def _build_scroll(self) -> QScrollArea:
        self.scroll = QScrollArea()
        self.scroll.setObjectName("ChatScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.content = QWidget()
        self.content.setObjectName("ChatContent")
        cv = QVBoxLayout(self.content)
        cv.setContentsMargins(12, 12, 12, 10)
        cv.setSpacing(10)

        self.empty_state = self._build_empty_state()
        cv.addWidget(self.empty_state)

        self.messages_layout = QVBoxLayout()
        self.messages_layout.setSpacing(10)
        cv.addLayout(self.messages_layout)

        self.live_layout = QVBoxLayout()
        self.live_layout.setSpacing(8)
        cv.addLayout(self.live_layout)

        self.busy_row = QWidget()
        bl = QHBoxLayout(self.busy_row)
        bl.setContentsMargins(2, 2, 2, 2)
        bl.setSpacing(6)
        dot = QLabel("●")
        dot.setStyleSheet("color: #2F6BFF; font-size: 10px; background: transparent;")
        bl.addWidget(dot)
        self.busy_label = QLabel(trf("助手正在处理中"))
        self.busy_label.setObjectName("BusyText")
        bl.addWidget(self.busy_label)
        bl.addStretch(1)
        self.busy_row.setVisible(False)
        cv.addWidget(self.busy_row)
        cv.addStretch(1)
        self.scroll.setWidget(self.content)
        return self.scroll

    def _build_empty_state(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 8, 4, 6)
        lay.setSpacing(8)
        title = QLabel(trf("用一句话修改当前 PDF"))
        title.setObjectName("ChatEmptyTitle")
        title.setWordWrap(True)
        lay.addWidget(title)
        desc = QLabel(trf("我会查看当前文档、调用编辑器工具完成修改，并实时显示在画布上。修改可以撤销，不会自动保存。"))
        desc.setObjectName("ChatEmptyText")
        desc.setWordWrap(True)
        lay.addWidget(desc)
        tip = QLabel(trf("试试这样说（点击后可直接修改再发送）："))
        tip.setObjectName("ChatEmptyText")
        tip.setWordWrap(True)
        lay.addSpacing(2)
        lay.addWidget(tip)
        for text in EXAMPLES:
            btn = QPushButton(text)
            btn.setProperty("variant", "chip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda checked=False, t=text: self._use_example(t))
            lay.addWidget(btn)
        return box

    def _build_footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("ChatFooter")
        fl = QVBoxLayout(footer)
        fl.setContentsMargins(12, 8, 12, 10)
        fl.setSpacing(7)

        # Notification bar (connection error / tool disconnected / temporary error)
        self.banner = QFrame()
        self.banner.setObjectName("ChatBanner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(9, 7, 7, 7)
        bl.setSpacing(6)
        self.banner_label = QLabel("")
        self.banner_label.setObjectName("ChatBannerText")
        self.banner_label.setWordWrap(True)
        bl.addWidget(self.banner_label, 1)
        self.btn_banner_retry = QPushButton(trf("重试"))
        self.btn_banner_retry.setProperty("variant", "primary")
        self.btn_banner_retry.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_banner_retry.setStyleSheet("padding: 4px 9px; font-size: 12px;")
        self.btn_banner_retry.clicked.connect(self._on_banner_retry)
        bl.addWidget(self.btn_banner_retry)
        self.btn_banner_close = QPushButton("×")
        self.btn_banner_close.setProperty("variant", "ghost")
        self.btn_banner_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_banner_close.setFixedSize(24, 24)
        self.btn_banner_close.setStyleSheet("padding: 0; font-size: 15px;")
        self.btn_banner_close.clicked.connect(lambda: self._hide_banner())
        bl.addWidget(self.btn_banner_close)
        self.banner.setVisible(False)
        fl.addWidget(self.banner)

        self.permission_layout = QVBoxLayout()
        self.permission_layout.setSpacing(6)
        fl.addLayout(self.permission_layout)

        self.editor = ChatInput()
        self.editor.submitRequested.connect(self._on_submit)
        self.editor.textChanged.connect(self._update_send_enabled)
        fl.addWidget(self.editor)

        row = QHBoxLayout()
        row.setSpacing(8)
        hint = QLabel(trf("Enter 发送 · Shift+Enter 换行"))
        hint.setObjectName("ChatInfo")
        row.addWidget(hint)
        row.addStretch(1)
        self.btn_stop = QPushButton(trf("停止"))
        self.btn_stop.setProperty("variant", "danger")
        self.btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop.setToolTip(trf("停止当前回复与后续工具调用"))
        self.btn_stop.setStyleSheet("padding: 6px 12px;")
        self.btn_stop.clicked.connect(lambda: self.stopRequested.emit())
        self.btn_stop.setVisible(False)
        row.addWidget(self.btn_stop)
        self.btn_send = QPushButton(trf("发送"))
        self.btn_send.setProperty("variant", "primary")
        self.btn_send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_send.setMinimumWidth(74)
        self.btn_send.setStyleSheet("padding: 6px 14px;")
        self.btn_send.clicked.connect(self._on_submit)
        row.addWidget(self.btn_send)
        fl.addLayout(row)
        return footer

    # ==================================================================
    # External state slot (connected by MainWindow to ChatWorker signals)
    # ==================================================================
    def apply_state(self, state: str, detail: str = "") -> None:
        self._state = state
        if state == "idle":
            self._set_pill(trf("未连接"), "PillGray")
            self.info_label.setText(trf("等待连接本机 OpenCode…"))
            self._hide_banner()
            self.btn_new.setEnabled(False)
            self.history_combo.setEnabled(False)
            self.busy_row.setVisible(False)
            self._busy_timer.stop()
        elif state == "connecting":
            self._set_pill(trf("连接中"), "PillAmber")
            self.info_label.setText(trf("正在发现本机 OpenCode 服务…"))
            self.info_label.setToolTip("")
            self._show_banner(trf("正在连接本机 OpenCode，请稍候…"), kind="connect", retry=False, persistent=True)
            self.btn_new.setEnabled(False)
            self.history_combo.setEnabled(False)
            self.busy_row.setVisible(False)
            self._busy_timer.stop()
        elif state == "ready":
            self._set_pill(trf("已连接"), "PillGreen")
            if self._banner_kind in ("connect", "mcp"):
                self._hide_banner()
            self._apply_info_label()
            self._maybe_warn_mcp()
        elif state == "unavailable":
            self._set_pill(trf("未连接"), "PillRed")
            self.info_label.setText(trf("OpenCode 暂不可用"))
            self.info_label.setToolTip(detail)
            self._show_banner(detail or trf("OpenCode 暂不可用，请检查安装与配置后重试。"), kind="connect", retry=True, persistent=True)
            self.busy_row.setVisible(False)
            self._busy_timer.stop()
        else:
            self._set_pill(trf("连接失败"), "PillRed")
            self.info_label.setText(trf("连接 OpenCode 时出错"))
            self.info_label.setToolTip(detail)
            self._show_banner(detail or trf("连接 OpenCode 时出现错误，请点击重试。"), kind="connect", retry=True, persistent=True)
            self.busy_row.setVisible(False)
            self._busy_timer.stop()
        self._update_controls()

    def on_info_changed(self, info: dict[str, Any]) -> None:
        self._info = dict(info) if isinstance(info, dict) else {}
        if self._state == "ready":
            self._apply_info_label()
            if self._info.get("mcp_status") == "connected":
                if self._banner_kind in ("mcp", "connect"):
                    self._hide_banner()
            else:
                self._maybe_warn_mcp()

    def on_sessions_changed(self, sessions: Any) -> None:
        self._sessions = list(sessions) if isinstance(sessions, list) else []
        self.history_combo.blockSignals(True)
        try:
            self.history_combo.clear()
            current_index = -1
            for i, item in enumerate(self._sessions):
                sid = str(item.get("id") or "")
                title = str(item.get("title") or trf("新对话"))
                label = title if len(title) <= 28 else title[:27] + "…"
                self.history_combo.addItem(label, sid)
                self.history_combo.setItemData(i, title, Qt.ItemDataRole.ToolTipRole)
                if item.get("current"):
                    current_index = i
            if not self._sessions:
                self.history_combo.addItem(trf("暂无历史对话"), None)
                current_index = 0
            if current_index >= 0:
                self.history_combo.setCurrentIndex(current_index)
        finally:
            self.history_combo.blockSignals(False)
        self._update_controls()

    def on_messages_changed(self, messages: Any) -> None:
        self._messages = list(messages) if isinstance(messages, list) else []
        self._rebuild_messages()

    def on_permissions_changed(self, permissions: Any) -> None:
        self._permissions = list(permissions) if isinstance(permissions, list) else []
        self._rebuild_permissions()

    # ---------------- Model Selection ----------------
    def _find_model_index(self, model: Optional[dict[str, Any]]) -> int:
        if not isinstance(model, dict):
            return 0
        provider = str(model.get("providerID") or "")
        mid = str(model.get("id") or "")
        for i in range(1, self.model_combo.count()):
            data = self.model_combo.itemData(i)
            if isinstance(data, dict) and data.get("providerID") == provider and data.get("id") == mid:
                return i
        return 0

    def _fill_variants(self, model: Optional[dict[str, Any]], selected_variant: str = "") -> None:
        self._model_syncing = True
        try:
            self.variant_combo.clear()
            self.variant_combo.addItem(trf("默认"), "")
            if isinstance(model, dict):
                entry = next(
                    (
                        m
                        for m in self._models
                        if m.get("providerID") == model.get("providerID") and m.get("id") == model.get("id")
                    ),
                    None,
                )
                for vid in (entry or {}).get("variants") or []:
                    self.variant_combo.addItem(str(vid), str(vid))
            idx = self.variant_combo.findData(selected_variant or "")
            self.variant_combo.setCurrentIndex(max(0, idx))
            self.variant_combo.setEnabled(
                self._state == "ready"
                and not self._busy
                and self.model_combo.currentIndex() > 0
                and self.variant_combo.count() > 1
            )
        finally:
            self._model_syncing = False

    def on_models_changed(self, models: Any) -> None:
        self._models = [m for m in (models or []) if isinstance(m, dict)]
        self._model_syncing = True
        try:
            self.model_combo.clear()
            self.model_combo.addItem(trf("跟随 OpenCode 默认"), None)
            for m in self._models:
                provider = str(m.get("providerID") or "")
                name = str(m.get("name") or m.get("id") or "")
                self.model_combo.addItem(f"{provider} · {name}", {"providerID": provider, "id": str(m.get("id") or "")})
            self.model_combo.setCurrentIndex(self._find_model_index(self._current_model))
        finally:
            self._model_syncing = False
        self._fill_variants(self._current_model, str((self._current_model or {}).get("variant") or ""))
        self._update_controls()

    def on_current_model_changed(self, model: Any) -> None:
        self._current_model = dict(model) if isinstance(model, dict) else None
        self._model_syncing = True
        try:
            self.model_combo.setCurrentIndex(self._find_model_index(self._current_model))
        finally:
            self._model_syncing = False
        self._fill_variants(self._current_model, str((self._current_model or {}).get("variant") or ""))
        self._update_controls()

    def _on_model_activated(self, index: int) -> None:
        if self._model_syncing or self._state != "ready" or self._busy:
            return
        data = self.model_combo.itemData(index)
        if not isinstance(data, dict):
            self._fill_variants(None)
            self.setModelRequested.emit(None)
            return
        self._fill_variants(data, "")
        self.setModelRequested.emit({"providerID": data.get("providerID"), "id": data.get("id"), "variant": ""})

    def _on_variant_activated(self, index: int) -> None:
        if self._model_syncing or self._state != "ready" or self._busy:
            return
        data = self.model_combo.itemData(self.model_combo.currentIndex())
        if not isinstance(data, dict):
            return
        variant = str(self.variant_combo.itemData(index) or "")
        self.setModelRequested.emit({"providerID": data.get("providerID"), "id": data.get("id"), "variant": variant})

    def on_busy_changed(self, busy: bool) -> None:
        self._busy = bool(busy)
        if self._busy:
            self._dot_count = 0
            self.busy_label.setText(trf("助手正在处理中…"))
            self.busy_row.setVisible(self._state == "ready")
            self._busy_timer.start()
        else:
            self._busy_timer.stop()
            self.busy_row.setVisible(False)
        self._update_controls()
        if not self._busy:
            # In some paths, liveTextCleared is not received separately; clean up here as a fallback
            self._clear_live_widgets()

    def on_live_text_updated(self, message_id: str, text: str) -> None:
        if not message_id:
            return
        complete_ids = {str(m.get("id")) for m in self._messages if isinstance(m, dict) and m.get("type") == "assistant"}
        if message_id in complete_ids:
            self._remove_live_widget(message_id)
            return
        self._live_texts[message_id] = text
        if not text.strip():
            self._remove_live_widget(message_id)
            return
        bar = self.scroll.verticalScrollBar()
        near_bottom = bar.value() >= bar.maximum() - 90
        widget = self._live_widgets.get(message_id)
        if widget is None:
            bubble = QFrame()
            bubble.setObjectName("AssistantBubble")
            bubble.setMaximumWidth(366)
            bl = QVBoxLayout(bubble)
            bl.setContentsMargins(10, 8, 10, 8)
            label = QLabel()
            label.setObjectName("AssistantMarkdown")
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
            )
            label.setOpenExternalLinks(True)
            label.setMaximumWidth(344)
            bl.addWidget(label)
            self.live_layout.addWidget(bubble)
            self._live_widgets[message_id] = (bubble, label)
        else:
            _bubble, label = widget
        label.setText(_markdown_to_html(text))
        self.empty_state.setVisible(False)
        self._scroll_to_bottom(force=near_bottom)

    def on_live_text_cleared(self) -> None:
        self._clear_live_widgets()
        if not self._messages:
            self.empty_state.setVisible(True)

    def on_error_occurred(self, message: str) -> None:
        if self._state != "ready":
            return
        # Persistent MCP warnings take priority and are not overridden by temporary errors
        if self._banner_kind == "mcp" and self.banner.isVisible():
            return
        self._show_banner(message, kind="error", retry=False, persistent=False, autohide_ms=7000)

    # ==================================================================
    # Internal refresh
    # ==================================================================
    def _set_pill(self, text: str, style_name: str) -> None:
        self.status_pill.setText(text)
        if self.status_pill.objectName() != style_name:
            self.status_pill.setObjectName(style_name)
            self.status_pill.style().unpolish(self.status_pill)
            self.status_pill.style().polish(self.status_pill)

    def _apply_info_label(self) -> None:
        info = self._info
        if not info:
            self.info_label.setText(trf("已连接本机 OpenCode"))
            self.info_label.setToolTip("")
            return
        full_parts = []
        if info.get("version"):
            full_parts.append(f"OpenCode {info.get('version')}")
        if info.get("model"):
            full_parts.append(str(info.get("model")))
        mcp_status = str(info.get("mcp_status") or "")
        if mcp_status and mcp_status != "connected":
            full_parts.append(trf(f"PDF 工具：{mcp_status}"))
        full = " · ".join(full_parts) if full_parts else trf("已连接本机 OpenCode")
        fm = self.info_label.fontMetrics()
        avail = max(120, (self.width() - 30) if self.width() > 120 else 310)
        self.info_label.setText(fm.elidedText(full, Qt.TextElideMode.ElideRight, avail))
        self.info_label.setToolTip(full)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        try:
            self._apply_info_label()
        except Exception:
            pass

    def _maybe_warn_mcp(self) -> None:
        if self._state != "ready":
            return
        info = self._info
        if not info:
            return
        status = str(info.get("mcp_status") or "")
        if status and status != "connected":
            self._show_banner(
                trf(f"PDF 工具尚未连接到 OpenCode（状态：{status}）。如果无法修改文档，请点击重试；仍不行可重启 OpenCode 或本应用。"),
                kind="mcp",
                retry=True,
                persistent=True,
            )

    def _show_banner(
        self,
        text: str,
        kind: str = "error",
        retry: bool = False,
        persistent: bool = False,
        autohide_ms: int = 0,
    ) -> None:
        self._banner_kind = kind
        self.banner_label.setText(text)
        self.btn_banner_retry.setVisible(bool(retry))
        self.btn_banner_close.setVisible(kind not in ("connect",) or not persistent)
        self.banner.setVisible(True)
        self._banner_timer.stop()
        if autohide_ms > 0 and not persistent:
            self._banner_timer.start(int(autohide_ms))

    def _hide_banner(self) -> None:
        self._banner_timer.stop()
        self._banner_kind = ""
        self.banner.setVisible(False)

    def _on_banner_timeout(self) -> None:
        if self._banner_kind == "error":
            self._hide_banner()

    def _on_banner_retry(self) -> None:
        self._hide_banner()
        self.reconnectRequested.emit()

    def _update_controls(self) -> None:
        ready = self._state == "ready"
        busy = self._busy
        self.editor.setEnabled(ready)
        self.btn_new.setEnabled(ready and not busy)
        self.history_combo.setEnabled(ready and not busy and len(self._sessions) > 0)
        self.btn_send.setEnabled(ready and not busy and bool(self.editor.toPlainText().strip()))
        self.btn_stop.setVisible(ready and busy)
        self.btn_stop.setEnabled(ready and busy)
        self.model_combo.setEnabled(ready and not busy)
        self.variant_combo.setEnabled(
            ready
            and not busy
            and self.model_combo.currentIndex() > 0
            and self.variant_combo.count() > 1
        )
        self.busy_row.setVisible(ready and busy)

    def _update_send_enabled(self) -> None:
        # Input text changes: update only the send button to avoid relayout of other states
        ready = self._state == "ready"
        self.btn_send.setEnabled(ready and not self._busy and bool(self.editor.toPlainText().strip()))

    def _tick_busy(self) -> None:
        if not self._busy:
            return
        self._dot_count = (self._dot_count + 1) % 4
        self.busy_label.setText(trf("助手正在处理中") + "…" * (self._dot_count if self._dot_count else 1))

    # ---------- Message Rendering ----------
    def _make_user_widget(self, text: str) -> QWidget:
        outer = QWidget()
        hl = QHBoxLayout(outer)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        hl.addStretch(1)
        bubble = QFrame()
        bubble.setObjectName("UserBubble")
        bubble.setMaximumWidth(312)
        bl = QVBoxLayout(bubble)
        bl.setContentsMargins(11, 8, 11, 8)
        bl.setSpacing(0)
        label = QLabel(text)
        label.setObjectName("UserText")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.setMaximumWidth(292)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bl.addWidget(label)
        hl.addWidget(bubble, 0, Qt.AlignmentFlag.AlignRight)
        return outer

    def _make_assistant_widget(self, msg: dict[str, Any]) -> Optional[QWidget]:
        content = msg.get("content")
        if not isinstance(content, list):
            return None
        container = QWidget()
        container.setMaximumWidth(366)
        container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(container)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        has_visible = False
        for part in content:
            if not isinstance(part, dict):
                continue
            ptype = part.get("type")
            if ptype == "text":
                text = str(part.get("text") or "")
                if text.strip():
                    lay.addWidget(self._make_markdown_bubble(text))
                    has_visible = True
            elif ptype == "tool":
                card = ToolCard(part)
                lay.addWidget(card)
                has_visible = True
            # reasoning is hidden by default; other types such as shell are not displayed for now
        return container if has_visible else None

    def _make_markdown_bubble(self, text: str) -> QFrame:
        bubble = QFrame()
        bubble.setObjectName("AssistantBubble")
        bubble.setMaximumWidth(366)
        bl = QVBoxLayout(bubble)
        bl.setContentsMargins(10, 8, 10, 8)
        bl.setSpacing(0)
        label = QLabel()
        label.setObjectName("AssistantMarkdown")
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        label.setOpenExternalLinks(True)
        label.setMaximumWidth(344)
        label.setText(_markdown_to_html(text))
        bl.addWidget(label)
        return bubble

    def _rebuild_messages(self) -> None:
        bar = self.scroll.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 80
        _clear_layout(self.messages_layout)
        count = 0
        for msg in reversed(self._messages):
            if not isinstance(msg, dict):
                continue
            mtype = msg.get("type")
            if mtype == "user":
                text = msg.get("text")
                if not text and isinstance(msg.get("payload"), dict):
                    text = msg.get("payload", {}).get("text")
                if isinstance(text, str) and text.strip():
                    self.messages_layout.addWidget(self._make_user_widget(text))
                    count += 1
            elif mtype == "assistant":
                widget = self._make_assistant_widget(msg)
                if widget is not None:
                    self.messages_layout.addWidget(widget)
                    count += 1
        self.empty_state.setVisible(count == 0)
        self._reconcile_live_widgets()
        self._scroll_to_bottom(force=self._busy or at_bottom)

    def _reconcile_live_widgets(self) -> None:
        complete_ids = {str(m.get("id")) for m in self._messages if isinstance(m, dict) and m.get("type") == "assistant"}
        for mid in list(self._live_texts.keys()):
            if mid in complete_ids:
                self._live_texts.pop(mid, None)
                self._remove_live_widget(mid)

    def _remove_live_widget(self, message_id: str) -> None:
        entry = self._live_widgets.pop(message_id, None)
        if entry is not None:
            bubble, _label = entry
            self.live_layout.removeWidget(bubble)
            bubble.setParent(None)
            bubble.deleteLater()

    def _clear_live_widgets(self) -> None:
        self._live_texts.clear()
        for mid in list(self._live_widgets.keys()):
            self._remove_live_widget(mid)

    def _scroll_to_bottom(self, force: bool = True) -> None:
        if not force:
            return
        QTimer.singleShot(20, self._do_scroll_to_bottom)

    def _do_scroll_to_bottom(self) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
        except Exception:
            pass

    # ---------- Permission Requests ----------
    def _rebuild_permissions(self) -> None:
        _clear_layout(self.permission_layout)
        for item in self._permissions:
            card = QFrame()
            card.setObjectName("PermissionCard")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(5)
            action = str(item.get("action") or trf("操作"))
            title = QLabel(trf(f"需要你的确认：{action}"))
            title.setObjectName("PermissionTitle")
            title.setWordWrap(True)
            lay.addWidget(title)
            lines = []
            if item.get("resources"):
                lines.append(trf("对象：") + _short(item.get("resources"), 120))
            if item.get("message"):
                lines.append(_short(item.get("message"), 140))
            if not lines:
                lines.append(trf("助手请求执行一项需要授权的操作。"))
            text_label = QLabel("\n".join(lines))
            text_label.setObjectName("PermissionText")
            text_label.setWordWrap(True)
            lay.addWidget(text_label)
            btns = QHBoxLayout()
            btns.setSpacing(6)
            btns.addStretch(1)
            rid = str(item.get("id") or "")
            b_once = QPushButton(trf("允许一次"))
            b_once.setProperty("variant", "primary")
            b_always = QPushButton(trf("总是允许"))
            b_reject = QPushButton(trf("拒绝"))
            b_reject.setProperty("variant", "danger")
            for b in (b_once, b_always, b_reject):
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                b.setStyleSheet("padding: 4px 9px; font-size: 12px;")
            b_once.clicked.connect(lambda checked=False, r=rid, c=card: self._on_permission_clicked(r, "once", c))
            b_always.clicked.connect(lambda checked=False, r=rid, c=card: self._on_permission_clicked(r, "always", c))
            b_reject.clicked.connect(lambda checked=False, r=rid, c=card: self._on_permission_clicked(r, "reject", c))
            btns.addWidget(b_reject)
            btns.addWidget(b_always)
            btns.addWidget(b_once)
            lay.addLayout(btns)
            self.permission_layout.addWidget(card)

    def _on_permission_clicked(self, request_id: str, decision: str, card: QFrame) -> None:
        if not request_id:
            return
        # Disable the card's buttons and wait for the permission list to refresh
        try:
            for b in card.findChildren(QPushButton):
                b.setEnabled(False)
        except Exception:
            pass
        self.permissionReplyRequested.emit(request_id, decision)

    # ---------- Interaction ----------
    def _use_example(self, text: str) -> None:
        if not self.editor.isEnabled():
            return
        self.editor.setPlainText(text)
        self.editor.setFocus()
        cursor = self.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.editor.setTextCursor(cursor)

    def _on_submit(self) -> None:
        if self._state != "ready" or self._busy:
            return
        text = self.editor.toPlainText().strip()
        if not text:
            return
        self.editor.clear()
        self.editor.setFocus()
        self.sendRequested.emit(text)
        self._update_send_enabled()

    def _on_new_clicked(self) -> None:
        if self._state == "ready" and not self._busy:
            self.newSessionRequested.emit()

    def _on_history_activated(self, index: int) -> None:
        if self._state != "ready" or self._busy:
            return
        sid = self.history_combo.itemData(index)
        if not sid:
            return
        current = str(self._info.get("session_id") or "")
        if sid != current:
            self.sessionSwitchRequested.emit(str(sid))

    def focus_input(self) -> None:
        if self.editor.isEnabled():
            self.editor.setFocus()
