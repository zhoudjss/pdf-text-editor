"""Main window: toolbar, thumbnails, canvas, properties panel, and all interaction logic."""
from __future__ import annotations
from ..i18n import trf

import os
import time
import traceback
from typing import Optional

import pymupdf
from PySide6.QtCore import QEventLoop, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, i18n
from ..ai import workspace as ai_workspace
from ..ai.chat_panel import ChatPanel
from ..ai.chat_worker import ChatWorker
from ..ai.mcp_server import McpBridgeServer
from ..ai.pdf_tools import PdfToolService
from ..ai.qt_bridge import ToolRequestEmitter
from ..document import DocumentSession, PdfOpenError, PdfPasswordError
from ..fonts import strip_subset
from ..models import EditOp, TextBlock, new_op_id, rect_tuple
from ..scan import ocr_items_to_blocks
from .canvas import MARGIN, PageCanvas
from .dialogs import TextEditDialog, _hex_color
from .theme import APP_QSS
from .welcome import WelcomeWidget
from .widgets import OcrThread, ThumbCard

DEFAULT_STATUS = trf("单击选中文字，双击文字或按 Enter 编辑；按 Ctrl+Z 撤销，Ctrl+S 另存为新文件")


class MainWindow(QMainWindow):
    def __init__(self, initial_path: Optional[str] = None) -> None:
        super().__init__()
        self.session: Optional[DocumentSession] = None
        self.current_page: int = 0
        self.zoom: float = 1.0
        self.selected_id: Optional[str] = None
        self.add_mode: bool = False
        self._cards: list[ThumbCard] = []
        self._syncing_thumb = False
        self._ocr_worker: Optional[OcrThread] = None
        self._ocr_pending: Optional[dict] = None
        self._ocr_failed_pages: set[int] = set()
        self._saved_signature: tuple = tuple()
        self._shortcuts: list[QShortcut] = []
        self._mcp_port: Optional[int] = None
        self._mcp_server: Optional[McpBridgeServer] = None
        self._tool_emitter: Optional[ToolRequestEmitter] = None
        self._tool_service: Optional[PdfToolService] = None
        self.ai_workspace_dir: Optional[str] = None
        self._chat_worker: Optional[ChatWorker] = None

        try:
            saved_lang = str(ai_workspace.load_state().get("language") or "en")
        except Exception:
            saved_lang = "en"
        i18n.set_language(saved_lang)
        self.setWindowTitle(i18n.translate_text(APP_NAME, i18n.get_language()))
        self.resize(1440, 900)
        self.setMinimumSize(1180, 730)
        self.setAcceptDrops(True)
        self._build_ui()
        self._update_lang_button()
        self._bind_shortcuts()
        self._init_ai_bridge()
        self._show_empty_state()
        if initial_path:
            QTimer.singleShot(120, lambda: self.load_pdf(initial_path))

    # =====================================================================
    # UI Construction
    # =====================================================================
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("RootWindow")
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_topbar())

        self.editor_wrap = QWidget()
        ed = QHBoxLayout(self.editor_wrap)
        ed.setContentsMargins(0, 0, 0, 0)
        ed.setSpacing(0)

        # Left-side thumbnails
        self.left_panel = QFrame()
        self.left_panel.setObjectName("LeftPanel")
        self.left_panel.setFixedWidth(188)
        lv = QVBoxLayout(self.left_panel)
        lv.setContentsMargins(10, 12, 8, 10)
        lv.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 4, 0)
        h = QLabel(trf("页面"))
        h.setObjectName("PanelHeading")
        head.addWidget(h)
        head.addStretch(1)
        self.lbl_thumb_count = QLabel("")
        self.lbl_thumb_count.setObjectName("Muted")
        head.addWidget(self.lbl_thumb_count)
        lv.addLayout(head)
        self.thumb_list = QListWidget()
        self.thumb_list.setObjectName("ThumbList")
        self.thumb_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.thumb_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.thumb_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.thumb_list.setSpacing(2)
        self.thumb_list.currentRowChanged.connect(self._on_thumb_row_changed)
        lv.addWidget(self.thumb_list, 1)
        ed.addWidget(self.left_panel)

        # Center welcome page / canvas
        self.center_stack = QStackedWidget()
        self.center_stack.setMinimumWidth(200)
        self.welcome = WelcomeWidget()
        self.welcome.openRequested.connect(self.open_file_dialog)
        self.center_stack.addWidget(self.welcome)
        self._build_canvas()
        self.center_stack.addWidget(self.scroll)
        ed.addWidget(self.center_stack, 1)

        # Right-side properties panel
        self.right_panel = self._build_right_panel()
        ed.addWidget(self.right_panel)

        # Editor + collapsible AI assistant chat panel
        self.chat_panel = ChatPanel()
        self.chat_panel.setVisible(False)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.editor_wrap)
        self.splitter.addWidget(self.chat_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.chat_panel.closeRequested.connect(self._on_chat_close_requested)
        root.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self._build_statusbar()

    def _tool_button(self, text: str, tooltip: str, object_name: str = "ToolButton", checkable: bool = False) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setObjectName(object_name)
        b.setToolTip(tooltip)
        b.setCheckable(checkable)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        b.setAutoRaise(False)
        return b

    def _vline(self) -> QFrame:
        f = QFrame()
        f.setObjectName("VLine")
        f.setFixedWidth(1)
        f.setFixedHeight(26)
        return f

    def _build_topbar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(60)
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(16, 8, 16, 8)
        hl.setSpacing(6)

        mark = QLabel("PDF")
        mark.setObjectName("BrandMark")
        mark.setFixedSize(40, 28)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(mark)
        brand = QLabel(trf("文字编辑器"))
        brand.setObjectName("BrandTitle")
        hl.addWidget(brand)
        hl.addSpacing(6)

        self.file_label = QLabel(trf("未打开文件"))
        self.file_label.setObjectName("FileNameLabel")
        self.file_label.setMinimumWidth(80)
        self.file_label.setMaximumWidth(200)
        hl.addWidget(self.file_label)
        hl.addWidget(self._vline())

        self.btn_open = self._tool_button(trf("打开"), trf("打开 PDF 文件 (Ctrl+O)"), "ToolButton")
        self.btn_open.clicked.connect(self.open_file_dialog)
        hl.addWidget(self.btn_open)

        self.btn_add = self._tool_button(trf("＋ 添加文字"), trf("在页面上拖出一个文字框 (Ctrl+T)"), "ToolButtonAccent", checkable=True)
        self.btn_add.toggled.connect(self._on_add_mode_toggled)
        hl.addWidget(self.btn_add)

        self.btn_ocr = self._tool_button(trf("OCR 识别本页"), trf("对当前页做离线 OCR 文字识别 (Ctrl+R)"), "ToolButtonAccent")
        self.btn_ocr.clicked.connect(self._on_ocr_button)
        hl.addWidget(self.btn_ocr)

        self.btn_chat = self._tool_button(trf("AI 助手"), trf("打开/收起 AI 助手：用自然语言修改当前 PDF"), "ToolButtonAccent", checkable=True)
        self.btn_chat.toggled.connect(self._on_chat_toggled)
        hl.addWidget(self.btn_chat)
        hl.addWidget(self._vline())

        self.btn_undo = self._tool_button(trf("↶ 撤销"), trf("撤销上一步修改 (Ctrl+Z)"), "ToolButton")
        self.btn_undo.clicked.connect(self._undo)
        hl.addWidget(self.btn_undo)
        self.btn_redo = self._tool_button(trf("↷ 重做"), trf("重做被撤销的修改 (Ctrl+Y)"), "ToolButton")
        self.btn_redo.clicked.connect(self._redo)
        hl.addWidget(self.btn_redo)
        hl.addWidget(self._vline())

        self.btn_zoom_out = self._tool_button("−", trf("缩小 (Ctrl+-)"), "ToolButton")
        self.btn_zoom_out.setFixedWidth(34)
        self.btn_zoom_out.clicked.connect(lambda: self.zoom_by(1 / 1.15))
        hl.addWidget(self.btn_zoom_out)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setObjectName("ZoomLabel")
        self.zoom_label.setFixedWidth(48)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hl.addWidget(self.zoom_label)
        self.btn_zoom_in = self._tool_button("＋", trf("放大 (Ctrl+=)"), "ToolButton")
        self.btn_zoom_in.setFixedWidth(34)
        self.btn_zoom_in.clicked.connect(lambda: self.zoom_by(1.15))
        hl.addWidget(self.btn_zoom_in)
        self.btn_fit = self._tool_button(trf("适配宽度"), trf("让页面宽度适应窗口 (Ctrl+0)"), "ToolButton")
        self.btn_fit.clicked.connect(self.fit_width)
        hl.addWidget(self.btn_fit)

        hl.addStretch(1)
        self.btn_lang = self._tool_button("EN", trf("切换界面语言 / Switch language"), "ToolButton")
        self.btn_lang.setFixedWidth(48)
        self.btn_lang.clicked.connect(self._toggle_language)
        hl.addWidget(self.btn_lang)
        hl.addSpacing(4)
        self.btn_save = self._tool_button(trf("保存为…"), trf("将修改结果另存为新的 PDF (Ctrl+S)"), "SaveButton")
        self.btn_save.clicked.connect(self.save_as)
        hl.addWidget(self.btn_save)
        return bar

    def _update_lang_button(self) -> None:
        if not hasattr(self, "btn_lang"):
            return
        is_en = i18n.get_language() == "en"
        self.btn_lang.setText("中文" if is_en else "EN")
        self.btn_lang.setToolTip("Switch language / 切换界面语言" if is_en else "切换界面语言 / Switch language")

    def _toggle_language(self) -> None:
        new_lang = "en" if i18n.get_language() == "zh" else "zh"
        i18n.set_language(new_lang)
        try:
            ai_workspace.update_state(language=new_lang)
        except Exception:
            pass
        i18n.retranslate_widget_tree(self)
        self._update_lang_button()

    def _build_canvas(self) -> None:
        self.scroll = QScrollArea()
        self.scroll.setObjectName("CanvasScroll")
        self.scroll.setWidgetResizable(False)
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.viewport().setStyleSheet("background: #E9EDF4;")
        # Allow the canvas to narrow when squeezed by the window/chat panel; zoom and scrollbars adapt the page
        self.scroll.setMinimumWidth(200)
        self.canvas = PageCanvas()
        self.canvas.blockClicked.connect(self._on_block_clicked)
        self.canvas.blockDoubleClicked.connect(self._on_block_double_clicked)
        self.canvas.emptyClicked.connect(self._on_empty_clicked)
        self.canvas.boxDrawn.connect(self._on_box_drawn)
        self.canvas.addBoxInvalid.connect(self._on_add_box_invalid)
        self.canvas.zoomStepRequested.connect(self._on_zoom_step)
        self.scroll.setWidget(self.canvas)

    def _make_field_row(self, parent_layout: QVBoxLayout, label_text: str, value_widget: QWidget, label_width: int = 56) -> QLabel:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        lab = QLabel(label_text)
        lab.setObjectName("FieldLabel")
        lab.setFixedWidth(label_width)
        lab.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        row.addWidget(lab)
        row.addWidget(value_widget, 1)
        parent_layout.addLayout(row)
        return lab

    def _build_right_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("RightPanel")
        panel.setFixedWidth(304)
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        content = QWidget()
        content.setObjectName("RightContent")
        content.setStyleSheet("QWidget#RightContent{background: transparent;}")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)

        # --- Page Info ---
        sec1 = QLabel(trf("页面信息"))
        sec1.setObjectName("SectionTitle")
        cl.addWidget(sec1)
        card1 = QFrame()
        card1.setObjectName("InfoCard")
        c1 = QVBoxLayout(card1)
        c1.setContentsMargins(12, 11, 12, 11)
        c1.setSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.lbl_page_value = QLabel("—")
        self.lbl_page_value.setObjectName("FieldValue")
        row.addWidget(self.lbl_page_value)
        row.addStretch(1)
        self.pill_page_type = QLabel(trf("电子文字页"))
        self.pill_page_type.setObjectName("PillBlue")
        row.addWidget(self.pill_page_type)
        c1.addLayout(row)
        self.lbl_ocr = QLabel("")
        self.lbl_ocr.setObjectName("Muted")
        self.lbl_ocr.setWordWrap(True)
        c1.addWidget(self.lbl_ocr)
        self.lbl_ops = QLabel(trf("本页尚未修改"))
        self.lbl_ops.setObjectName("Muted")
        c1.addWidget(self.lbl_ops)
        cl.addWidget(card1)

        cl.addSpacing(2)
        # --- Selected Text ---
        sec2 = QLabel(trf("选中文字"))
        sec2.setObjectName("SectionTitle")
        cl.addWidget(sec2)

        # Empty State
        self.sel_empty = QFrame()
        self.sel_empty.setObjectName("InfoCard")
        e_lay = QVBoxLayout(self.sel_empty)
        e_lay.setContentsMargins(14, 16, 14, 16)
        e_lay.setSpacing(7)
        aa = QLabel("Aa")
        aa.setFixedSize(38, 38)
        aa.setAlignment(Qt.AlignmentFlag.AlignCenter)
        aa.setStyleSheet(
            "background:#E8F0FF; color:#2F6BFF; border-radius:10px; font-size:15px; font-weight:800;"
        )
        e_lay.addWidget(aa, 0, Qt.AlignmentFlag.AlignHCenter)
        ph = QLabel(trf("单击页面上的文字"))
        ph.setObjectName("PlaceholderTitle")
        ph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        e_lay.addWidget(ph)
        hint = QLabel(trf("选中后，双击文字或点击下方“编辑文字”进行修改。\n扫描页上的蓝色虚线框标出了可编辑区域。"))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        e_lay.addWidget(hint)
        cl.addWidget(self.sel_empty)

        # Details state
        self.sel_detail = QFrame()
        self.sel_detail.setObjectName("InfoCard")
        dl = QVBoxLayout(self.sel_detail)
        dl.setContentsMargins(12, 12, 12, 12)
        dl.setSpacing(8)
        self.lbl_excerpt = QLabel("")
        self.lbl_excerpt.setObjectName("Excerpt")
        self.lbl_excerpt.setWordWrap(True)
        self.lbl_excerpt.setMaximumHeight(86)
        dl.addWidget(self.lbl_excerpt)

        self.lbl_sel_font = QLabel("—")
        self.lbl_sel_font.setObjectName("FieldValue")
        self.lbl_sel_font.setWordWrap(True)
        self._make_field_row(dl, trf("字体"), self.lbl_sel_font)
        self.lbl_sel_size = QLabel("—")
        self.lbl_sel_size.setObjectName("FieldValue")
        self._make_field_row(dl, trf("字号"), self.lbl_sel_size)
        color_wrap = QWidget()
        crow = QHBoxLayout(color_wrap)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(7)
        self.swatch = QLabel()
        self.swatch.setFixedSize(14, 14)
        self.swatch.setStyleSheet("background:#1F2937; border-radius:4px; border:1px solid #C9D2E0;")
        crow.addWidget(self.swatch)
        self.lbl_sel_color = QLabel("#1F2937")
        self.lbl_sel_color.setObjectName("FieldValue")
        crow.addWidget(self.lbl_sel_color)
        crow.addStretch(1)
        self._make_field_row(dl, trf("颜色"), color_wrap)

        self.conf_wrap = QWidget()
        cfrow = QHBoxLayout(self.conf_wrap)
        cfrow.setContentsMargins(0, 0, 0, 0)
        cfrow.setSpacing(8)
        self.conf_lab = QLabel(trf("OCR 置信度"))
        self.conf_lab.setObjectName("FieldLabel")
        self.conf_lab.setFixedWidth(56)
        self.lbl_sel_conf = QLabel("—")
        self.lbl_sel_conf.setObjectName("FieldValue")
        cfrow.addWidget(self.conf_lab)
        cfrow.addWidget(self.lbl_sel_conf, 1)
        dl.addWidget(self.conf_wrap)

        self.lbl_sel_note = QLabel("")
        self.lbl_sel_note.setObjectName("Muted")
        self.lbl_sel_note.setWordWrap(True)
        dl.addWidget(self.lbl_sel_note)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.btn_edit = QPushButton(trf("编辑文字"))
        self.btn_edit.setProperty("variant", "primary")
        self.btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit.setToolTip(trf("打开文字编辑窗口 (Enter)"))
        self.btn_edit.clicked.connect(self._edit_selected)
        self.btn_delete = QPushButton(trf("删除"))
        self.btn_delete.setProperty("variant", "danger")
        self.btn_delete.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete.setToolTip(trf("删除选中的文字，可用 Ctrl+Z 撤销 (Delete)"))
        self.btn_delete.clicked.connect(self._delete_selected)
        btn_row.addWidget(self.btn_edit, 1)
        btn_row.addWidget(self.btn_delete)
        dl.addLayout(btn_row)
        self.sel_detail.setVisible(False)
        cl.addWidget(self.sel_detail)

        cl.addSpacing(2)
        # --- Operation Tips ---
        sec3 = QLabel(trf("操作提示"))
        sec3.setObjectName("SectionTitle")
        cl.addWidget(sec3)
        tip_card = QFrame()
        tip_card.setObjectName("InfoCard")
        tl = QVBoxLayout(tip_card)
        tl.setContentsMargins(12, 11, 12, 11)
        tip = QLabel(
            trf("• 单击文字选中，双击或按 Enter 编辑\n"
            "• 点击“添加文字”，在页面上拖出文本框\n"
            "• 扫描页首次打开会自动进行 OCR 识别\n"
            "• 文字过长时可勾选“自动换行”或“自动缩放”\n"
            "• 保存时为另存新文件，不覆盖原 PDF")
        )
        tip.setObjectName("TipText")
        tip.setWordWrap(True)
        tl.addWidget(tip)
        cl.addWidget(tip_card)

        cl.addStretch(1)
        footer = QLabel(trf("本机离线处理 · 无需联网"))
        footer.setObjectName("Muted")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(footer)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        return panel

    def _build_statusbar(self) -> None:
        sb = QStatusBar()
        sb.setSizeGripEnabled(False)
        sb.setFixedHeight(30)
        self.status_msg = QLabel(trf("打开一个 PDF 文件开始编辑"))
        self.status_msg.setObjectName("StatusMessage")
        sb.addWidget(self.status_msg, 1)
        self.status_page = QLabel("")
        self.status_page.setObjectName("StatusPage")
        sb.addPermanentWidget(self.status_page)
        self.setStatusBar(sb)

    def _bind_shortcuts(self) -> None:
        bindings = [
            ("Ctrl+O", self.open_file_dialog),
            ("Ctrl+S", self.save_as),
            ("Ctrl+Z", self._undo),
            ("Ctrl+Y", self._redo),
            ("Ctrl+Shift+Z", self._redo),
            ("Delete", self._delete_selected),
            ("Return", self._edit_selected),
            ("Esc", self._on_escape),
            ("Ctrl+0", self.fit_width),
            ("Ctrl+=", lambda: self.zoom_by(1.15)),
            ("Ctrl+-", lambda: self.zoom_by(1 / 1.15)),
            ("Ctrl+T", lambda: self._toggle_add_mode()),
            ("Ctrl+R", self._on_ocr_button),
        ]
        for seq, slot in bindings:
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(slot)
            self._shortcuts.append(sc)

    # =====================================================================
    # Status and UI Refresh
    # =====================================================================
    def _set_status(self, text: str) -> None:
        self.status_msg.setText(text)

    def _set_pill(self, label: QLabel, text: str, style_name: str) -> None:
        label.setText(text)
        if label.objectName() != style_name:
            label.setObjectName(style_name)
            label.style().unpolish(label)
            label.style().polish(label)

    def _signature(self) -> tuple:
        if self.session is None:
            return tuple()
        out = []
        for op in self.session.ops:
            out.append(
                (
                    op.block_id,
                    op.new_text,
                    op.font_family,
                    round(float(op.font_size), 2),
                    tuple(op.color),
                    bool(op.bold),
                    bool(op.italic),
                    op.align,
                    bool(op.auto_fit),
                    bool(op.wrap),
                    bool(op.is_new),
                )
            )
        return tuple(out)

    def _is_dirty(self) -> bool:
        return self.session is not None and self._signature() != self._saved_signature

    def _show_empty_state(self) -> None:
        self.center_stack.setCurrentIndex(0)
        self.left_panel.setVisible(False)
        self.right_panel.setVisible(False)
        self.chat_panel.setVisible(False)
        if self.btn_chat.isChecked():
            self.btn_chat.blockSignals(True)
            self.btn_chat.setChecked(False)
            self.btn_chat.blockSignals(False)
        self.file_label.setText(trf("未打开文件"))
        self.file_label.setToolTip("")
        self.setWindowTitle(i18n.translate_text(APP_NAME, i18n.get_language()))
        self.zoom_label.setText("--")
        self.status_page.setText("")
        self._set_status(trf("打开一个 PDF 文件开始编辑"))
        self._update_actions()

    def _update_title(self) -> None:
        if self.session is None:
            self.setWindowTitle(i18n.translate_text(APP_NAME, i18n.get_language()))
            self.file_label.setText(trf("未打开文件"))
            self.file_label.setToolTip("")
            return
        name = os.path.basename(self.session.path)
        dirty = self._is_dirty()
        mark = " *" if dirty else ""
        self.setWindowTitle(f"{name}{mark} — {APP_NAME}")
        fm = self.file_label.fontMetrics()
        elided = fm.elidedText(name + mark, Qt.TextElideMode.ElideMiddle, 190)
        self.file_label.setText(elided)
        self.file_label.setToolTip(self.session.path)

    def _update_zoom_label(self) -> None:
        self.zoom_label.setText(f"{int(round(self.zoom * 100))}%")

    def _update_status_page(self) -> None:
        if self.session is None:
            self.status_page.setText("")
            return
        self.status_page.setText(trf(f"第 {self.current_page + 1} / {self.session.page_count} 页  ·  缩放 {int(round(self.zoom * 100))}%"))

    def _update_actions(self) -> None:
        has = self.session is not None
        dirty = self._is_dirty()
        self.btn_add.setEnabled(has)
        self.btn_save.setEnabled(has and dirty)
        self.btn_undo.setEnabled(has and self.session.can_undo)  # type: ignore[union-attr]
        self.btn_redo.setEnabled(has and self.session.can_redo)  # type: ignore[union-attr]
        for b in (self.btn_zoom_in, self.btn_zoom_out, self.btn_fit):
            b.setEnabled(has)
        self.btn_chat.setEnabled(has)
        if not has:
            self.btn_ocr.setEnabled(False)
            self.btn_ocr.setText(trf("OCR 识别本页"))
            self.zoom_label.setText("--")
            return
        info = self.session.page_info(self.current_page)
        pending_here = bool(self._ocr_pending and self._ocr_pending.get("page") == self.current_page)
        loaded_ocr = bool(info.ocr_loaded and info.blocks and info.blocks[0].kind == "scan")
        if info.kind == "scan":
            if pending_here:
                txt = trf("正在识别…")
            elif info.ocr_loaded and info.blocks:
                txt = trf("已完成 OCR")
            elif info.ocr_loaded:
                txt = trf("重新 OCR")
            else:
                txt = trf("OCR 识别本页")
        else:
            txt = trf("重新 OCR") if loaded_ocr else trf("OCR 识别本页")
        self.btn_ocr.setText(txt)
        can = self.session.can_ocr(self.current_page)
        self.btn_ocr.setEnabled(can and self._ocr_worker is None and not pending_here)
        # Ensure the Add Text button state matches internal state (avoid triggering toggled)
        if self.btn_add.isChecked() != self.add_mode:
            self.btn_add.blockSignals(True)
            self.btn_add.setChecked(self.add_mode)
            self.btn_add.blockSignals(False)

    def _update_panel(self) -> None:
        if self.session is None:
            return
        session = self.session
        page = self.current_page
        info = session.page_info(page)
        self.lbl_page_value.setText(trf(f"第 {page + 1} / {session.page_count} 页"))
        ocr_loaded_scan = bool(info.ocr_loaded and info.blocks and info.blocks[0].kind == "scan")
        if info.kind == "scan":
            self._set_pill(self.pill_page_type, trf("扫描图片页"), "PillAmber")
        elif ocr_loaded_scan:
            self._set_pill(self.pill_page_type, trf("OCR 识别页"), "PillBlue")
        else:
            self._set_pill(self.pill_page_type, trf("电子文字页"), "PillBlue")

        n_blocks = len(info.blocks)
        pending_here = bool(self._ocr_pending and self._ocr_pending.get("page") == page)
        pending_any = self._ocr_pending is not None or (self._ocr_worker is not None and self._ocr_worker.isRunning())
        if pending_here:
            self.lbl_ocr.setText(trf("正在识别文字…（首次加载模型可能需要几秒）"))
        elif info.kind == "scan":
            if info.ocr_loaded:
                if n_blocks:
                    self.lbl_ocr.setText(trf(f"OCR 已完成，共识别 {n_blocks} 处文字"))
                else:
                    self.lbl_ocr.setText(trf("OCR 已完成，但未识别到文字，可点击上方“重新 OCR”重试"))
            elif pending_any:
                self.lbl_ocr.setText(trf("排队等待 OCR 识别…"))
            elif page in self._ocr_failed_pages:
                self.lbl_ocr.setText(trf("OCR 识别失败，可点击上方 OCR 按钮重试"))
            else:
                self.lbl_ocr.setText(trf("等待 OCR 识别…"))
        else:
            if ocr_loaded_scan:
                self.lbl_ocr.setText(trf(f"已通过 OCR 识别 {n_blocks} 处文字"))
            else:
                self.lbl_ocr.setText(trf(f"原生文字层，共 {n_blocks} 处可编辑"))
        n_ops = len(session.ops_for_page(page))
        self.lbl_ops.setText(trf(f"本页已修改 {n_ops} 处") if n_ops else trf("本页尚未修改"))

        # Selected text
        block: Optional[TextBlock] = None
        if self.selected_id:
            for b in session.page_blocks(page):
                if b.id == self.selected_id:
                    block = b
                    break
        if block is None:
            self.selected_id = None
            self.sel_empty.setVisible(True)
            self.sel_detail.setVisible(False)
            return
        self.sel_empty.setVisible(False)
        self.sel_detail.setVisible(True)
        op = session.op_for_block(block.id)
        cur_text = op.new_text if op is not None else block.text
        excerpt = " ⏎ ".join(part.strip() for part in cur_text.strip().split("\n"))
        if len(excerpt) > 100:
            excerpt = excerpt[:72] + " … " + excerpt[-24:]
        if not excerpt:
            excerpt = trf("（文字已删除，点击“编辑文字”可重新填写）")
        self.lbl_excerpt.setText(excerpt)

        family_key = op.font_family if op is not None else block.font_family
        bold = op.bold if op is not None else block.bold
        italic = op.italic if op is not None else block.italic
        size = op.font_size if op is not None else block.font_size
        color = tuple(op.color if op is not None else block.color)
        note = ""
        if block.kind == "digital" and op is None:
            try:
                choice = session.catalog.resolve_digital(block, block.text, session.doc, session.doc[page])
                family_key = choice.family_key
                bold, italic = choice.bold, choice.italic
                note = choice.note
            except Exception:
                note = ""
        elif block.kind == "scan":
            if op is not None and not op.is_new:
                note = trf("扫描件文字 · 字体为视觉匹配结果，可在编辑窗口中更换")
            else:
                note = trf("扫描件文字 · 编辑时会自动进行视觉字体匹配")
        elif op is not None and not op.is_new:
            raw = strip_subset(block.raw_font or "")
            note = trf(f"原字体：{raw or '未知'} · 当前：{session.catalog.display(family_key)}")
        elif op is not None and op.is_new:
            note = trf("新增文本框 · 可双击继续修改或删除")

        style = session.catalog.display(family_key)
        if bold:
            style += trf(" · 粗体")
        if italic:
            style += trf(" · 斜体")
        self.lbl_sel_font.setText(style)
        self.lbl_sel_size.setText(f"{float(size):.1f} pt")
        hexv = _hex_color(color)  # type: ignore[arg-type]
        self.swatch.setStyleSheet(f"background:{hexv}; border-radius:4px; border:1px solid #C9D2E0;")
        self.lbl_sel_color.setText(hexv)
        if block.kind == "scan" and not (op is not None and op.is_new):
            self.conf_wrap.setVisible(True)
            self.lbl_sel_conf.setText(f"{block.confidence * 100:.1f}%")
        else:
            self.conf_wrap.setVisible(False)
        self.lbl_sel_note.setText(note)
        self.lbl_sel_note.setVisible(bool(note))

    def _refresh_after_change(self, reload_canvas: bool = True, refresh_thumb: bool = True) -> None:
        if self.session is None:
            return
        # Clean up selected items that no longer exist
        if self.selected_id:
            ids = {b.id for b in self.session.page_blocks(self.current_page)}
            if self.selected_id not in ids:
                self.selected_id = None
        self.canvas.selected_id = self.selected_id
        if reload_canvas:
            self.canvas.reload()
        else:
            self.canvas.refresh_blocks()
        if refresh_thumb:
            self._refresh_thumb(self.current_page)
        self._update_panel()
        self._update_actions()
        self._update_title()
        self._update_status_page()
        if self.session.apply_errors:
            self._set_status(trf("操作已应用，但存在问题：") + self.session.apply_errors[-1])

    # =====================================================================
    # Open / Initialize Document
    # =====================================================================
    def open_file_dialog(self) -> None:
        start_dir = os.path.dirname(self.session.path) if self.session is not None else os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(self, trf("打开 PDF 文件"), start_dir, trf("PDF 文件 (*.pdf);;所有文件 (*.*)"))
        if path:
            self.load_pdf(path)

    def load_pdf(self, path: str) -> bool:
        if self.session is not None and not self._confirm_discard():
            return False
        path = os.path.abspath(path)
        pwd = ""
        attempts = 0
        session: Optional[DocumentSession] = None
        while attempts < 4:
            try:
                session = DocumentSession(path, pwd)
                break
            except PdfPasswordError:
                if attempts >= 3:
                    QMessageBox.warning(self, trf("无法打开"), trf("密码错误次数过多，已取消打开。"))
                    return False
                text, ok = QInputDialog.getText(
                    self,
                    trf("需要密码"),
                    trf("该 PDF 已加密，请输入打开密码："),
                    QLineEdit.EchoMode.Password,
                )
                if not ok:
                    return False
                pwd = text
                attempts += 1
            except Exception as exc:
                QMessageBox.critical(self, trf("无法打开 PDF"), trf(f"打开文件失败：\n{exc}"))
                return False
        if session is None:
            return False
        self._set_session(session)
        return True

    def _set_session(self, session: DocumentSession) -> None:
        old = self.session
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.session = session
            self.current_page = 0
            self.zoom = 1.0
            self.selected_id = None
            self.add_mode = False
            self._ocr_failed_pages = set()
            self._ocr_pending = None
            self._saved_signature = self._signature()
            self.canvas.add_mode = False
            self.center_stack.setCurrentIndex(1)
            self.left_panel.setVisible(True)
            self.right_panel.setVisible(True)
            self._build_thumbnails()
            self.canvas.set_document(session, 0, 1.0)
            self._select_thumb_row(0)
            self.scroll.verticalScrollBar().setValue(0)
            self._update_zoom_label()
            self._update_panel()
            self._update_actions()
            self._update_title()
            self._update_status_page()
            self._set_status(DEFAULT_STATUS)
        finally:
            QApplication.restoreOverrideCursor()
        if old is not None and old is not session:
            try:
                old.close()
            except Exception:
                pass
        QTimer.singleShot(0, self.fit_width)
        QTimer.singleShot(30, self._maybe_start_ocr)

    def _thumb_badge(self, page_index: int) -> str:
        if self.session is None:
            return ""
        info = self.session.page_info(page_index)
        if info.kind == "scan":
            return trf("扫描件")
        if info.ocr_loaded and info.blocks and info.blocks[0].kind == "scan":
            return "OCR"
        return trf("电子版")

    def _render_thumb(self, page_index: int) -> QPixmap:
        info = self.session.page_info(page_index)  # type: ignore[union-attr]
        target_w, target_h = 124.0, 136.0
        zoom = min(target_w / max(1.0, info.width), target_h / max(1.0, info.height))
        zoom = max(0.04, min(2.0, zoom))
        pix = self.session.render_page(page_index, zoom)  # type: ignore[union-attr]
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(img)
        if pm.width() > 128 or pm.height() > 140:
            pm = pm.scaled(128, 140, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return pm

    def _build_thumbnails(self) -> None:
        self._syncing_thumb = True
        try:
            self.thumb_list.clear()
            self._cards = []
            if self.session is None:
                return
            for i in range(self.session.page_count):
                try:
                    pm = self._render_thumb(i)
                except Exception:
                    pm = QPixmap(100, 140)
                    pm.fill(QColor("#E5E9F0"))
                item = QListWidgetItem()
                item.setSizeHint(QSize(156, 196))
                self.thumb_list.addItem(item)
                card = ThumbCard(i, pm, self._thumb_badge(i), self.thumb_list)
                self.thumb_list.setItemWidget(item, card)
                self._cards.append(card)
            self.lbl_thumb_count.setText(trf(f"共 {self.session.page_count} 页"))
        finally:
            self._syncing_thumb = False

    def _refresh_thumb(self, page_index: int) -> None:
        if self.session is None or page_index < 0 or page_index >= len(self._cards):
            return
        try:
            pm = self._render_thumb(page_index)
            self._cards[page_index].set_pixmap(pm)
            self._cards[page_index].set_badge(self._thumb_badge(page_index))
        except Exception:
            pass

    def _select_thumb_row(self, row: int) -> None:
        self._syncing_thumb = True
        try:
            if 0 <= row < self.thumb_list.count():
                self.thumb_list.setCurrentRow(row)
                item = self.thumb_list.item(row)
                if item is not None:
                    self.thumb_list.scrollToItem(item)
            for i, card in enumerate(self._cards):
                card.set_selected(i == row)
        finally:
            self._syncing_thumb = False

    def _on_thumb_row_changed(self, row: int) -> None:
        if self._syncing_thumb or self.session is None or row < 0 or row == self.current_page:
            return
        self._go_to_page(row)

    # =====================================================================
    # Page Navigation and Zoom
    # =====================================================================
    def _exit_add_mode(self) -> None:
        if not self.add_mode:
            return
        self.add_mode = False
        self.canvas.set_add_mode(False)
        self.btn_add.blockSignals(True)
        self.btn_add.setChecked(False)
        self.btn_add.blockSignals(False)

    def _go_to_page(self, page_index: int) -> None:
        if self.session is None:
            return
        if page_index < 0 or page_index >= self.session.page_count:
            return
        self._exit_add_mode()
        self.current_page = page_index
        self.selected_id = None
        self.canvas.set_page(page_index)
        self._select_thumb_row(page_index)
        self.scroll.verticalScrollBar().setValue(0)
        self._update_zoom_label()
        self._update_panel()
        self._update_actions()
        self._update_title()
        self._update_status_page()
        info = self.session.page_info(page_index)
        if info.kind == "scan":
            self._set_status(trf("扫描图片页：识别文字后，单击虚线框选中，双击即可修改。"))
        else:
            self._set_status(DEFAULT_STATUS)
        self._maybe_start_ocr()

    def _apply_zoom(self, new_zoom: float, keep_position: bool = True) -> None:
        if self.session is None:
            return
        new_zoom = max(0.3, min(4.0, float(new_zoom)))
        vbar = self.scroll.verticalScrollBar()
        hbar = self.scroll.horizontalScrollBar()
        v_ratio = vbar.value() / max(1, vbar.maximum()) if keep_position else 0.0
        h_ratio = hbar.value() / max(1, hbar.maximum()) if keep_position else 0.0
        self.zoom = new_zoom
        self.canvas.set_zoom(new_zoom)
        self._update_zoom_label()
        self._update_status_page()
        self._update_actions()

        def restore():
            try:
                if keep_position:
                    vbar.setValue(int(v_ratio * vbar.maximum()))
                    hbar.setValue(int(h_ratio * hbar.maximum()))
                else:
                    vbar.setValue(0)
                    hbar.setValue(0)
            except Exception:
                pass

        QTimer.singleShot(0, restore)

    def fit_width(self) -> None:
        if self.session is None:
            return
        info = self.session.page_info(self.current_page)
        avail = self.scroll.viewport().width() - MARGIN * 2 - 14
        if avail < 100:
            avail = 700
        z = avail / max(1.0, info.width)
        self._apply_zoom(z, keep_position=False)

    def zoom_by(self, factor: float) -> None:
        if self.session is None:
            return
        self._apply_zoom(self.zoom * factor, keep_position=True)

    def _on_zoom_step(self, step: int) -> None:
        self.zoom_by(1.15 if step > 0 else 1 / 1.15)

    # =====================================================================
    # Selection and Editing
    # =====================================================================
    def _find_block(self, block_id: str) -> Optional[TextBlock]:
        if self.session is None:
            return None
        for b in self.session.page_blocks(self.current_page):
            if b.id == block_id:
                return b
        return None

    def _select_block(self, block_id: Optional[str]) -> None:
        self.selected_id = block_id
        self.canvas.set_selected(block_id)
        self._update_panel()

    def _on_block_clicked(self, block_id: str) -> None:
        self._select_block(block_id)
        self._set_status(trf("已选中文字：双击文字，或按 Enter / 点击右侧“编辑文字”进行修改。"))

    def _on_empty_clicked(self) -> None:
        if self.selected_id is not None:
            self._select_block(None)
            self._set_status(DEFAULT_STATUS)

    def _on_block_double_clicked(self, block_id: str) -> None:
        self._select_block(block_id)
        self._open_edit_dialog(block_id)

    def _edit_selected(self) -> None:
        if self.session is None or not self.selected_id:
            return
        # Do nothing when focus is in an input field, etc. (the main window has no input fields; this is just a safeguard)
        self._open_edit_dialog(self.selected_id)

    def _open_edit_dialog(self, block_id: str) -> None:
        if self.session is None:
            return
        block = self._find_block(block_id)
        if block is None:
            return
        session = self.session
        existing = session.op_for_block(block_id)
        scan_score: Optional[float] = None
        if existing is not None:
            op = existing.copy()
        elif block.kind == "scan":
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            QApplication.processEvents()
            try:
                op, match = session.make_matched_scan_op(block)
                if match is not None:
                    scan_score = float(match.score)
            finally:
                QApplication.restoreOverrideCursor()
        else:
            op = session.make_default_op(block)
        dlg = TextEditDialog(
            session, block, op, is_new=False, parent=self, scan_score=scan_score, already_edited=existing is not None
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            result = dlg.result_op()
            if result is None:
                return
            self.session.upsert_op(result)
            self.selected_id = block_id
            if result.new_text.strip():
                msg = trf("已更新文字。")
            else:
                msg = trf("已删除文字，可按 Ctrl+Z 撤销。")
            self._refresh_after_change(reload_canvas=True, refresh_thumb=True)
            self._set_status(msg)

    def _on_add_mode_toggled(self, checked: bool) -> None:
        if self.session is None:
            self.btn_add.blockSignals(True)
            self.btn_add.setChecked(False)
            self.btn_add.blockSignals(False)
            return
        self.add_mode = bool(checked)
        if self.add_mode:
            self._select_block(None)
            self.canvas.set_add_mode(True)
            self._set_status(trf("添加文字：在页面上按住鼠标左键拖出一个文本框，松开后输入文字（Esc 取消）。"))
        else:
            self.canvas.set_add_mode(False)
            self._set_status(DEFAULT_STATUS)
        self._update_actions()

    def _toggle_add_mode(self) -> None:
        if self.session is None:
            return
        self.btn_add.setChecked(not self.btn_add.isChecked())

    def _on_add_box_invalid(self) -> None:
        self._set_status(trf("文本框太小了：请按住鼠标拖拽，画出一个比文字稍大的矩形区域。"))

    def _on_box_drawn(self, rect) -> None:
        if self.session is None:
            return
        self._exit_add_mode()
        session = self.session
        page = self.current_page
        info = session.page_info(page)
        ocr_scan = bool(info.ocr_loaded and info.blocks and info.blocks[0].kind == "scan")
        kind = "scan" if (info.kind == "scan" or ocr_scan) else "digital"
        bg_color = None
        try:
            vr = session.visual_rect(page, rect_tuple(rect))
            bg_color = self.canvas.sample_color_at_visual((vr.x0 + vr.x1) / 2.0, (vr.y0 + vr.y1) / 2.0)
        except Exception:
            bg_color = (255, 255, 255)
        default_family = "msyh" if session.catalog.exists("msyh") else session.catalog.default_family(trf("中文"))
        op = EditOp(
            id=new_op_id(),
            page=page,
            block_id="add-" + new_op_id(),
            kind=kind,
            rect=rect_tuple(rect),
            original_text="",
            new_text="",
            font_family=default_family,
            font_size=14.0,
            color=(31, 41, 55),
            bold=False,
            italic=False,
            angle=(-float(info.rotation % 360) if kind == "scan" else 0.0),
            is_new=True,
            origin=None,
            align="left",
            auto_fit=True,
            wrap=True,
            line_height=0.0,
            bg_color=bg_color,
            padding=2.0,
        )
        dlg = TextEditDialog(session, None, op, is_new=True, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            result = dlg.result_op()
            if result is None or not result.new_text.strip():
                self._set_status(trf("未添加文字。"))
                return
            self.session.upsert_op(result)
            self.selected_id = result.block_id
            self._refresh_after_change(reload_canvas=True, refresh_thumb=True)
            self._set_status(trf("已添加文字，可继续双击修改；按 Ctrl+Z 可撤销。"))
        else:
            self._set_status(DEFAULT_STATUS)

    def _delete_selected(self) -> None:
        if self.session is None or not self.selected_id:
            return
        block = self._find_block(self.selected_id)
        if block is None:
            return
        block_id = self.selected_id
        # Deleting a newly added empty text box or an already deleted block is meaningless; guard against it
        existing = self.session.op_for_block(block_id)
        if existing is not None and existing.is_new:
            self.session.delete_block(block_id)
            self.selected_id = None
            self._refresh_after_change(reload_canvas=True, refresh_thumb=True)
            self._set_status(trf("已移除新增的文本框，可按 Ctrl+Z 撤销。"))
            return
        self.session.delete_block(block_id)
        self._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        self._set_status(trf("已删除文字，可按 Ctrl+Z 撤销。"))

    def _undo(self) -> None:
        if self.session is None or not self.session.can_undo:
            self._on_escape()
            return
        if self.add_mode:
            self._exit_add_mode()
        self.session.undo()
        self._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        self._set_status(trf("已撤销上一步修改。"))

    def _redo(self) -> None:
        if self.session is None or not self.session.can_redo:
            return
        if self.add_mode:
            self._exit_add_mode()
        self.session.redo()
        self._refresh_after_change(reload_canvas=True, refresh_thumb=True)
        self._set_status(trf("已重做修改。"))

    def _on_escape(self) -> None:
        if self.add_mode:
            self._exit_add_mode()
            self._update_actions()
            self._set_status(trf("已取消添加文字。"))
        elif self.selected_id:
            self._select_block(None)
            self._set_status(DEFAULT_STATUS)

    # =====================================================================
    # OCR
    # =====================================================================
    def _on_ocr_button(self) -> None:
        if self.session is None:
            return
        if self._ocr_worker is not None:
            self._set_status(trf("OCR 正在识别中，请稍候…"))
            return
        if not self.session.can_ocr(self.current_page):
            self._set_status(trf("当前页已有修改或已完成识别；如需重新识别，请先撤销本页修改。"))
            return
        self._ocr_failed_pages.discard(self.current_page)
        self._start_ocr(self.current_page)

    def _maybe_start_ocr(self) -> None:
        if self.session is None or self._ocr_worker is not None:
            return
        page = self.current_page
        info = self.session.page_info(page)
        if info.kind == "scan" and not info.ocr_loaded and page not in self._ocr_failed_pages:
            if self.session.can_ocr(page) or len(info.blocks) == 0:
                self._start_ocr(page)

    def _start_ocr(self, page_index: int) -> None:
        if self.session is None or self._ocr_worker is not None:
            return
        session = self.session
        self._ocr_failed_pages.discard(page_index)
        scale = 2.2
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            bgr, scale = session.render_page_bgr(page_index, scale)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            self._ocr_failed_pages.add(page_index)
            self._set_status(trf(f"OCR 准备失败：{exc}"))
            self._update_panel()
            self._update_actions()
            return
        finally:
            if QApplication.overrideCursor() is not None:
                QApplication.restoreOverrideCursor()
        self._ocr_pending = {
            "page": page_index,
            "bgr": bgr,
            "scale": scale,
            "session": session,
        }
        worker = OcrThread(page_index, bgr, self)
        worker.recognized.connect(self._on_ocr_recognized)
        worker.failed.connect(self._on_ocr_failed)
        worker.finished.connect(self._on_ocr_thread_finished)
        self._ocr_worker = worker
        worker.start()
        self._set_status(trf(f"正在识别第 {page_index + 1} 页的文字，首次加载识别模型可能需要几秒钟…"))
        self._update_panel()
        self._update_actions()

    def _on_ocr_recognized(self, page_index: int, items) -> None:
        pending = self._ocr_pending
        if (
            pending is None
            or pending.get("page") != page_index
            or pending.get("session") is not self.session
        ):
            self._ocr_pending = None
            return
        session: DocumentSession = self.session
        self._ocr_pending = None
        try:
            page_obj = session.doc[page_index]
            blocks = ocr_items_to_blocks(
                items,
                pending["bgr"],
                pending["scale"],
                page_obj,
                page_index,
                session.catalog,
                rotation=session.page_info(page_index).rotation,
                derotation_matrix=session.derotation_matrix(page_index),
            )
            session.set_ocr_blocks(page_index, blocks)
            self._ocr_failed_pages.discard(page_index)
        except Exception as exc:
            traceback.print_exc()
            self._ocr_failed_pages.add(page_index)
            self._set_status(trf(f"OCR 结果处理失败：{exc}"))
            if self.current_page == page_index:
                self._update_panel()
                self._update_actions()
            return
        if self.current_page == page_index:
            self._refresh_after_change(reload_canvas=True, refresh_thumb=False)
            n = len(blocks)
            if n:
                self._set_status(trf(f"OCR 完成：识别到 {n} 处文字。单击选中，双击即可修改。"))
            else:
                self._set_status(trf("OCR 完成，但没有识别到文字。可调整页面清晰度后重试。"))
        else:
            self._update_actions()
            self._update_panel()

    def _on_ocr_failed(self, page_index: int, message: str) -> None:
        pending = self._ocr_pending
        if pending is not None and pending.get("session") is self.session:
            self._ocr_pending = None
        self._ocr_failed_pages.add(page_index)
        self._update_panel()
        self._update_actions()
        if self.session is not None and page_index == self.current_page:
            self._set_status(trf("OCR 识别失败。"))
            QMessageBox.warning(
                self,
                trf("OCR 识别失败"),
                trf(f"识别第 {page_index + 1} 页时出错：\n{message}\n\n可以点击工具栏的“OCR 识别本页”重试。"),
            )

    def _on_ocr_thread_finished(self) -> None:
        worker = self._ocr_worker
        self._ocr_worker = None
        if worker is not None:
            worker.deleteLater()
        # If the page/document changes during recognition, start OCR for the current page as well
        self._maybe_start_ocr()
        if self.session is not None:
            self._update_panel()
            self._update_actions()

    # =====================================================================
    # Built-in AI bridge (MCP)
    # =====================================================================
    def _init_ai_bridge(self) -> None:
        """Start a localhost-only MCP service and generate/update the dedicated OpenCode workspace configuration."""
        try:
            state = ai_workspace.ensure_state()
            token = str(state["mcp_token"])
            preferred = int(state["mcp_port"])
        except Exception:
            traceback.print_exc()
            return
        try:
            self._tool_emitter = ToolRequestEmitter(self)
            self._tool_emitter.request.connect(self._handle_tool_request, Qt.ConnectionType.QueuedConnection)
            self._tool_service = PdfToolService(self)
            server = McpBridgeServer(
                self._tool_emitter.invoke_from_thread,
                token,
                debug=bool(os.environ.get("PDF_EDITOR_DEBUG_BRIDGE")),
            )
            port = server.start(preferred)
            self._mcp_server = server
            self._mcp_port = int(port)
            if int(port) != preferred:
                ai_workspace.update_state(mcp_port=int(port))
            directory, _changed = ai_workspace.ensure_opencode_workspace(int(port), token)
            self.ai_workspace_dir = directory
        except Exception:
            traceback.print_exc()
            self._mcp_server = None
            self._mcp_port = None

    def _handle_tool_request(self, name: str, payload: dict) -> None:
        """Execute tool calls from the MCP service on the main thread and return results to the waiting HTTP thread."""
        try:
            if self._tool_service is None:
                result = (trf('{"ok": false, "error": "AI 桥接服务尚未就绪。"}'), True)
            else:
                result = self._tool_service.call(name, payload.get("arguments") or {})
        except Exception as exc:
            traceback.print_exc()
            result = (trf(f'{{"ok": false, "error": "工具执行异常：{type(exc).__name__}: {exc}"}}'), True)
        payload["result"] = result
        try:
            payload["event"].set()
        except Exception:
            pass

    def ensure_ocr_blocking(self, page_index: int, timeout: float = 75.0) -> tuple[bool, str]:
        """For AI tool calls: ensure OCR completes for the specified scanned page while keeping the UI event loop running."""
        if self.session is None:
            return False, trf("当前没有打开 PDF")
        session = self.session
        info = session.page_info(page_index)
        if info.ocr_loaded:
            return True, ""
        if info.kind != "scan":
            return False, trf("该页不是扫描图片页")
        if not session.can_ocr(page_index):
            return False, trf("该页已有修改，无法重新识别")
        if self.current_page != page_index:
            self._go_to_page(page_index)
        self._ocr_failed_pages.discard(page_index)
        deadline = time.time() + max(1.0, float(timeout))
        while time.time() < deadline:
            info = session.page_info(page_index)
            if info.ocr_loaded:
                return True, ""
            pending_here = bool(self._ocr_pending and self._ocr_pending.get("page") == page_index)
            if self._ocr_worker is None and not pending_here:
                self._start_ocr(page_index)
                if self._ocr_worker is None and not self._ocr_pending:
                    return False, trf("无法启动 OCR 识别")
            loop = QEventLoop(self)
            QTimer.singleShot(100, loop.quit)
            loop.exec()
            if page_index in self._ocr_failed_pages and self._ocr_worker is None:
                return False, trf("OCR 识别失败")
        return False, trf("OCR 识别超时")

    # =====================================================================
    # AI assistant chat panel
    # =====================================================================
    def _on_chat_close_requested(self) -> None:
        self.btn_chat.setChecked(False)

    def _on_chat_toggled(self, checked: bool) -> None:
        if not checked:
            self.chat_panel.setVisible(False)
            self._after_chat_visibility_changed()
            return
        if self.session is None:
            self.btn_chat.blockSignals(True)
            self.btn_chat.setChecked(False)
            self.btn_chat.blockSignals(False)
            return
        self.chat_panel.setVisible(True)
        self._ensure_chat_worker()
        self._after_chat_visibility_changed()

    def _after_chat_visibility_changed(self) -> None:
        self._resize_chat_splitter()
        # After the splitter and layout have actually taken effect, fit the page to the remaining canvas width
        QTimer.singleShot(100, self._fit_after_chat_toggle)
        QTimer.singleShot(260, self._fit_after_chat_toggle)

    def _fit_after_chat_toggle(self) -> None:
        if self.session is not None and self.isVisible():
            self.fit_width()

    def _resize_chat_splitter(self) -> None:
        if not self.chat_panel.isVisible():
            return
        total = int(self.splitter.width() or self.width())
        if total <= 0:
            return
        sizes = self.splitter.sizes()
        chat_w = sizes[1] if len(sizes) > 1 else 0
        # When first shown, Qt often only gives the minimum width (about 340); use the default width then, but preserve any larger width the user dragged out manually
        if not (346 <= chat_w <= 560):
            chat_w = min(430, max(390, int(total * 0.29)))
        self.splitter.setSizes([max(380, total - chat_w), chat_w])

    def _ensure_chat_worker(self) -> None:
        """Create the background worker thread and connect signals when the AI assistant is first opened."""
        if self._chat_worker is not None:
            return
        if not self.ai_workspace_dir:
            if self._mcp_server is None:
                self._init_ai_bridge()
            if not self.ai_workspace_dir:
                self.chat_panel.apply_state("error", trf("AI 桥接服务初始化失败，无法连接本机 OpenCode。请检查本机配置后重试。"))
                return
        self.chat_panel.apply_state("connecting", trf("正在连接本机 OpenCode…"))
        worker = ChatWorker(self.ai_workspace_dir, self)
        worker.stateChanged.connect(self.chat_panel.apply_state)
        worker.infoChanged.connect(self.chat_panel.on_info_changed)
        worker.modelsChanged.connect(self.chat_panel.on_models_changed)
        worker.currentModelChanged.connect(self.chat_panel.on_current_model_changed)
        worker.sessionsChanged.connect(self.chat_panel.on_sessions_changed)
        worker.messagesChanged.connect(self.chat_panel.on_messages_changed)
        worker.permissionsChanged.connect(self.chat_panel.on_permissions_changed)
        worker.busyChanged.connect(self.chat_panel.on_busy_changed)
        worker.liveTextUpdated.connect(self.chat_panel.on_live_text_updated)
        worker.liveTextCleared.connect(self.chat_panel.on_live_text_cleared)
        worker.errorOccurred.connect(self.chat_panel.on_error_occurred)
        self.chat_panel.sendRequested.connect(worker.send)
        self.chat_panel.stopRequested.connect(worker.interrupt)
        self.chat_panel.newSessionRequested.connect(worker.new_session)
        self.chat_panel.sessionSwitchRequested.connect(worker.switch_session)
        self.chat_panel.permissionReplyRequested.connect(worker.reply_permission)
        self.chat_panel.setModelRequested.connect(worker.set_model)
        self.chat_panel.reconnectRequested.connect(worker.reconnect)
        self._chat_worker = worker
        worker.start()

    def _shutdown_chat_worker(self) -> None:
        worker = self._chat_worker
        if worker is None:
            return
        try:
            worker.shutdown()
        except Exception:
            pass
        try:
            if worker.isRunning():
                if not worker.wait(6000):
                    worker.terminate()
                    worker.wait(2000)
        except Exception:
            pass
        self._chat_worker = None

    # =====================================================================
    # Save / Close / Drag and Drop
    # =====================================================================
    def save_as(self) -> bool:
        if self.session is None:
            return False
        base, _ = os.path.splitext(self.session.path)
        default = base + trf("_已编辑.pdf")
        path, _ = QFileDialog.getSaveFileName(self, trf("另存为新 PDF"), default, trf("PDF 文件 (*.pdf)"))
        if not path:
            return False
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        if os.path.abspath(path) == os.path.abspath(self.session.path):
            QMessageBox.warning(self, trf("不能覆盖原文件"), trf("为了保留原文件，请换一个文件名保存。\n原 PDF 不会被修改。"))
            return False
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.session.export(path)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            traceback.print_exc()
            QMessageBox.critical(self, trf("保存失败"), trf(f"保存 PDF 时出错：\n{exc}\n\n请检查文件是否被其他程序占用，或换一个保存位置重试。"))
            return False
        QApplication.restoreOverrideCursor()
        self._saved_signature = self._signature()
        self._update_title()
        self._update_actions()
        self._set_status(trf(f"已保存：{path}"))
        QMessageBox.information(self, trf("保存成功"), trf(f"已另存为：\n{path}\n\n原文件未被修改。"))
        return True

    def _confirm_discard(self) -> bool:
        if not self._is_dirty():
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(trf("未保存的修改"))
        box.setText(trf("当前 PDF 有尚未保存的修改。"))
        box.setInformativeText(trf("是否先保存为新的 PDF 文件？"))
        btn_save = box.addButton(trf("保存"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(trf("不保存"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton(trf("取消"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_save:
            return self.save_as()
        if clicked is btn_discard:
            return True
        return False

    def closeEvent(self, event) -> None:
        if not self._confirm_discard():
            event.ignore()
            return
        worker = self._ocr_worker
        if worker is not None and worker.isRunning():
            self._set_status(trf("正在等待 OCR 任务结束…"))
            QApplication.processEvents()
            if not worker.wait(20000):
                worker.terminate()
                worker.wait(2000)
        self._ocr_worker = None
        self._shutdown_chat_worker()
        if self._mcp_server is not None:
            try:
                self._mcp_server.stop()
            except Exception:
                pass
            self._mcp_server = None
        if self.session is not None:
            try:
                self.session.close()
            except Exception:
                pass
        event.accept()

    def dragEnterEvent(self, event) -> None:
        md = event.mimeData()
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".pdf"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile() and url.toLocalFile().lower().endswith(".pdf"):
                event.acceptProposedAction()
                QTimer.singleShot(0, lambda p=url.toLocalFile(): self.load_pdf(p))
                return
        event.ignore()
