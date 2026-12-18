"""Text edit dialog and live preview."""
from __future__ import annotations
from ..i18n import trf

from typing import Optional

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QKeySequence,
    QPainter,
    QShortcut,
    QTextOption,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..fonts import has_cjk, strip_subset
from ..models import EditOp, TextBlock

QT_FAMILY_NAMES = {
    "simsun": "SimSun",
    "msyh": "Microsoft YaHei",
    "simhei": "SimHei",
    "kaiti": "KaiTi",
    "fangsong": "FangSong",
    "dengxian": "DengXian",
    "arial": "Arial",
    "times": "Times New Roman",
    "calibri": "Calibri",
    "cambria": "Cambria",
    "consolas": "Consolas",
    "segoeui": "Segoe UI",
    "georgia": "Georgia",
    "verdana": "Verdana",
}


def _hex_color(rgb: tuple[int, int, int]) -> str:
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _is_dark(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return (0.299 * r + 0.587 * g + 0.114 * b) < 140


class FontPreviewWidget(QWidget):
    """Approximate the effect in the dialog using real fonts."""

    def __init__(self, session, parent=None) -> None:
        super().__init__(parent)
        self.session = session
        self.text = ""
        self.family_key = "msyh"
        self.font_size = 14.0
        self.color = (31, 41, 55)
        self.bold = False
        self.italic = False
        self.align = "left"
        self.wrap = True
        self.auto_fit = True
        self.bg_color = (255, 255, 255)
        self.mode = "new"  # new | digital | scan
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_state(self, **kwargs) -> None:
        for k, v in kwargs.items():
            if hasattr(self, k):
                setattr(self, k, v)
        self.update()

    def _effective_family(self) -> str:
        fam = self.session.catalog.families.get(self.family_key)
        if fam is None:
            return "Microsoft YaHei"
        if self.text and has_cjk(self.text) and not fam.cjk:
            return "Microsoft YaHei"
        return QT_FAMILY_NAMES.get(self.family_key, "Microsoft YaHei")

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = self.bg_color if self.mode == "scan" else (252, 252, 253)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(*bg))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(QColor("#DDE3EC"))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 8, 8)

        text = self.text.replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip():
            p.setPen(QColor("#9AA5B5"))
            f = QFont("Microsoft YaHei UI")
            f.setPixelSize(13)
            p.setFont(f)
            p.drawText(r.adjusted(14, 0, -14, 0), Qt.AlignmentFlag.AlignCenter, trf("输入文字后在此预览效果"))
            p.end()
            return

        pad = 16.0
        avail_w = max(20.0, r.width() - pad * 2)
        avail_h = max(20.0, r.height() - 14.0)
        align_h = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter, "right": Qt.AlignmentFlag.AlignRight}.get(
            self.align, Qt.AlignmentFlag.AlignLeft
        )

        def make_font(px: float) -> QFont:
            f = QFont(self._effective_family())
            f.setPixelSize(max(6, int(round(px))))
            f.setBold(bool(self.bold))
            f.setItalic(bool(self.italic))
            f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
            return f

        px = max(8.0, float(self.font_size) * 1.35)
        # Auto-scaling: simulate shrinking text to text box size in PDF
        wrap_flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignTop) | int(align_h)
        no_wrap_flags = int(Qt.AlignmentFlag.AlignTop) | int(align_h)
        for _ in range(60):
            font = make_font(px)
            fm = QFontMetricsF(font)
            if self.wrap:
                br = fm.boundingRect(QRectF(0, 0, avail_w, 10000.0), wrap_flags, text)
                too_wide_single = False
                too_tall = br.height() > avail_h
            else:
                lines = text.split("\n")
                too_wide_single = max((fm.horizontalAdvance(ln) for ln in lines), default=0.0) > avail_w
                too_tall = len(lines) * fm.lineSpacing() > avail_h
            if not self.auto_fit or (not too_wide_single and not too_tall) or px <= 7.0:
                break
            px *= 0.94

        p.setFont(make_font(px))
        p.setPen(QColor(*self.color))
        if self.wrap:
            # Word wrap mode: wrap lines to text box width
            p.drawText(r.adjusted(pad, 8, -pad, -6), wrap_flags, text)
        else:
            # Single-line/manual line break mode: preserve manual line breaks, shrink text when width is exceeded
            font = make_font(px)
            p.setFont(font)
            fm = QFontMetricsF(font)
            y = 8.0 + fm.ascent()
            for ln in text.split("\n"):
                w = fm.horizontalAdvance(ln)
                if self.align == "center":
                    x = pad + (avail_w - w) / 2.0
                elif self.align == "right":
                    x = pad + avail_w - w
                else:
                    x = pad
                p.drawText(
                    QRectF(x, y - fm.ascent(), w + 6, fm.height()),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    ln,
                )
                y += fm.lineSpacing()
        p.end()


class TextEditDialog(QDialog):
    def __init__(
        self,
        session,
        block: Optional[TextBlock],
        op: EditOp,
        *,
        is_new: bool,
        parent=None,
        scan_score: Optional[float] = None,
        already_edited: bool = False,
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.catalog = session.catalog
        self.block = block
        self.is_new = bool(is_new)
        self.already_edited = bool(already_edited)
        self.base_op = op.copy()
        self._result_op: Optional[EditOp] = None
        self._initializing = True
        self._color = tuple(op.color)  # type: ignore[assignment]
        self.auto_family = op.font_family
        self.auto_bold = bool(op.bold)
        self.auto_italic = bool(op.italic)
        self.auto_note = self._build_initial_note(scan_score)
        self.setObjectName("TextEditDialog")
        self.setWindowTitle(trf("添加文字") if is_new else trf("编辑文字"))
        self.setModal(True)
        self.setMinimumWidth(620)
        self._build_ui()
        self._initializing = False
        self._sync_style_controls(initial=True)
        if not is_new and block is not None and block.kind == "digital":
            self.align_combo.setEnabled(False)
            self.align_combo.setToolTip(trf("电子版替换文字会沿用原文字的起始位置，不支持改变对齐方式"))
        self._refresh_note()
        self._update_preview()
        self._update_ok_enabled()
        self._connect_signals()

    # ---------- Initialization ----------
    def _build_initial_note(self, scan_score: Optional[float]) -> str:
        c = self.catalog
        if self.is_new:
            return trf("提示：中文字符会自动使用含中文字形的字体；在页面上拖动可画出合适的文本框。")
        if self.block is None:
            return ""
        if self.block.kind == "scan":
            fam = c.display(self.base_op.font_family)
            if self.already_edited:
                return trf(f"当前字体：{fam}。扫描件没有字体信息，可在上方手动更换。")
            if scan_score is not None:
                return trf(f"视觉匹配：{fam}（相似度 {scan_score * 100:.0f}%）。扫描件没有字体信息，结果仅供参考，可在上方手动更换。")
            return trf(f"视觉匹配：{fam}。扫描件没有字体信息，可在上方手动更换字体。")
        # Digital Version
        raw = strip_subset(self.block.raw_font or "")
        if self.already_edited:
            return trf(f"原字体：{raw or '未知'} · 当前字体：{c.display(self.base_op.font_family)}（可手动更换）")
        try:
            choice = c.resolve_digital(self.block, self.block.text, self.session.doc, self.session.doc[self.block.page])
            if choice.note:
                return choice.note + trf("（可手动更换）")
        except Exception:
            pass
        return trf(f"原字体：{raw or '未知'} · 当前字体：{c.display(self.base_op.font_family)}")

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        card = QFrame()
        card.setObjectName("DialogCard")
        outer.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(8)

        # Title
        title_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        title = QLabel(trf("添加文字") if self.is_new else trf("编辑文字"))
        title.setObjectName("DialogTitle")
        subtitle = QLabel(
            trf("在页面上新增一个文字框，新文字会叠加在原有内容之上。")
            if self.is_new
            else (
                trf("将擦除原文字并用新文字替换，位置、颜色与字号会尽量保持原样。")
                if self.block is not None and self.block.kind == "digital"
                else trf("将修复原文字区域的纸张背景，再叠加新文字；新文字为可选中的矢量文本。")
            )
        )
        subtitle.setObjectName("DialogSubtitle")
        subtitle.setWordWrap(True)
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        title_row.addLayout(title_col)
        lay.addLayout(title_row)
        lay.addSpacing(2)

        # Original text
        if not self.is_new and self.block is not None:
            head = QHBoxLayout()
            lbl = QLabel(trf("原文字"))
            lbl.setObjectName("SectionTitle")
            head.addWidget(lbl)
            head.addStretch()
            if self.block.kind == "scan":
                conf = QLabel(trf(f"OCR 置信度 {self.block.confidence * 100:.1f}%"))
                conf.setObjectName("PillGray" if self.block.confidence < 0.9 else "PillGreen")
                head.addWidget(conf)
            lay.addLayout(head)
            self.original_view = QPlainTextEdit()
            self.original_view.setObjectName("OriginalText")
            self.original_view.setReadOnly(True)
            self.original_view.setPlainText(self.block.text or trf("（空）"))
            self.original_view.setFixedHeight(44)
            self.original_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            lay.addWidget(self.original_view)
        else:
            self.original_view = None

        # New text
        lbl_new = QLabel(trf("新文字"))
        lbl_new.setObjectName("SectionTitle")
        lay.addWidget(lbl_new)
        self.editor = QPlainTextEdit()
        self.editor.setPlainText(self.base_op.new_text or "")
        self.editor.setPlaceholderText(trf("在这里输入修改后的文字…"))
        self.editor.setMinimumHeight(74)
        self.editor.setMaximumHeight(108)
        self.editor.setTabChangesFocus(True)
        lay.addWidget(self.editor)

        # Font / Font Size / Color
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for col, text in enumerate((trf("字体"), trf("字号"), trf("颜色"))):
            l = QLabel(text)
            l.setObjectName("SectionTitle")
            grid.addWidget(l, 0, col)
        self.font_combo = QComboBox()
        self.font_combo.setMaxVisibleItems(16)
        self.font_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for fam in self.catalog.family_list():
            label = fam.display if not fam.cjk else fam.display
            self.font_combo.addItem(label, fam.key)
        idx = self.font_combo.findData(self.base_op.font_family)
        if idx < 0:
            idx = 0
        self.font_combo.setCurrentIndex(idx)
        grid.addWidget(self.font_combo, 1, 0)
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(4.0, 200.0)
        self.size_spin.setDecimals(1)
        self.size_spin.setSingleStep(0.5)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setValue(max(4.0, min(200.0, float(self.base_op.font_size))))
        self.size_spin.setFixedWidth(98)
        grid.addWidget(self.size_spin, 1, 1)
        self.color_btn = QPushButton()
        self.color_btn.setFixedSize(92, 34)
        self.color_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.color_btn.setToolTip(trf("点击选择文字颜色"))
        grid.addWidget(self.color_btn, 1, 2)
        grid.setColumnStretch(0, 1)
        lay.addLayout(grid)
        self._paint_color_button()

        # Styles and Layout
        opts_row = QHBoxLayout()
        opts_row.setSpacing(12)
        self.chk_bold = QCheckBox(trf("加粗"))
        self.chk_bold.setChecked(bool(self.base_op.bold))
        self.chk_italic = QCheckBox(trf("斜体"))
        self.chk_italic.setChecked(bool(self.base_op.italic))
        opts_row.addWidget(self.chk_bold)
        opts_row.addWidget(self.chk_italic)
        opts_row.addStretch(1)
        lbl_align = QLabel(trf("对齐"))
        lbl_align.setObjectName("SectionTitle")
        opts_row.addWidget(lbl_align)
        self.align_combo = QComboBox()
        self.align_combo.addItem(trf("左对齐"), "left")
        self.align_combo.addItem(trf("居中"), "center")
        self.align_combo.addItem(trf("右对齐"), "right")
        ai = self.align_combo.findData(self.base_op.align or "left")
        self.align_combo.setCurrentIndex(max(0, ai))
        self.align_combo.setFixedWidth(96)
        opts_row.addWidget(self.align_combo)
        lay.addLayout(opts_row)

        fit_row = QHBoxLayout()
        fit_row.setSpacing(18)
        self.chk_fit = QCheckBox(trf("自动缩放以适应区域"))
        self.chk_fit.setChecked(bool(self.base_op.auto_fit))
        self.chk_fit.setToolTip(trf("文字太长或超出文本框时自动缩小字号，避免压到周围内容"))
        self.chk_wrap = QCheckBox(trf("自动换行"))
        self.chk_wrap.setChecked(bool(self.base_op.wrap))
        self.chk_wrap.setToolTip(trf("到达文字框宽度时自动折行；关闭时只在手动换行处折行"))
        fit_row.addWidget(self.chk_fit)
        fit_row.addWidget(self.chk_wrap)
        fit_row.addStretch(1)
        lay.addLayout(fit_row)

        # Match information
        self.note_label = QLabel()
        self.note_label.setObjectName("MatchInfo")
        self.note_label.setWordWrap(True)
        self.note_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.note_label)

        # Preview
        lbl_prev = QLabel(trf("效果预览"))
        lbl_prev.setObjectName("SectionTitle")
        lay.addWidget(lbl_prev)
        self.preview = FontPreviewWidget(self.session)
        self.preview.bg_color = tuple(self.base_op.bg_color or (255, 255, 255))  # type: ignore[assignment]
        if self.is_new:
            # When adding text to a scanned page, use a color sampled from the page to simulate the paper background
            self.preview.mode = "scan" if (self.base_op.kind == "scan" and self.base_op.bg_color) else "new"
        else:
            self.preview.mode = self.block.kind if self.block is not None else "new"
        frame = QFrame()
        frame.setObjectName("PreviewFrame")
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(8, 8, 8, 8)
        fl.addWidget(self.preview)
        lay.addWidget(frame)

        # Bottom buttons
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        if not self.is_new and self.block is not None:
            self.btn_fill = QPushButton(trf("填入原文"))
            self.btn_fill.setProperty("variant", "ghost")
            self.btn_fill.setToolTip(trf("把原文字填回输入框"))
            btn_row.addWidget(self.btn_fill)
        else:
            self.btn_fill = None
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton(trf("取消"))
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.setDefault(False)
        self.btn_ok = QPushButton(trf("添加文字") if self.is_new else trf("确定修改"))
        self.btn_ok.setProperty("variant", "primary")
        self.btn_ok.setAutoDefault(False)
        self.btn_ok.setDefault(False)
        self.btn_ok.setMinimumWidth(104)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_ok)
        lay.addSpacing(4)
        lay.addLayout(btn_row)

        # Shortcuts
        for seq in ("Ctrl+Return", "Ctrl+Enter"):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(self._accept)
        self.editor.setFocus()
        cursor = self.editor.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.editor.setTextCursor(cursor)

    def _connect_signals(self) -> None:
        self.editor.textChanged.connect(self._on_text_changed)
        self.font_combo.currentIndexChanged.connect(self._on_font_changed)
        self.size_spin.valueChanged.connect(self._update_preview)
        self.chk_bold.toggled.connect(self._on_style_toggled)
        self.chk_italic.toggled.connect(self._on_style_toggled)
        self.align_combo.currentIndexChanged.connect(self._update_preview)
        self.chk_fit.toggled.connect(self._update_preview)
        self.chk_wrap.toggled.connect(self._update_preview)
        self.color_btn.clicked.connect(self._pick_color)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self._accept)
        if self.btn_fill is not None and self.block is not None:
            self.btn_fill.clicked.connect(lambda: self.editor.setPlainText(self.block.text))

    # ---------- State Synchronization ----------
    def _family(self) -> str:
        return str(self.font_combo.currentData() or self.base_op.font_family)

    def _paint_color_button(self) -> None:
        hexv = _hex_color(self._color)
        fg = "#FFFFFF" if _is_dark(self._color) else "#111827"
        self.color_btn.setText(hexv)
        self.color_btn.setStyleSheet(
            "QPushButton { background-color: %s; color: %s; border: 1px solid #C2CDDF; "
            "border-radius: 8px; font-weight: 700; font-size: 12px; padding: 6px 8px; }"
            "QPushButton:hover { border: 2px solid #2F6BFF; }" % (hexv, fg)
        )

    def _sync_style_controls(self, initial: bool = False) -> None:
        family = self._family()
        b_avail = self.catalog.style_available(family, True, False) or self.catalog.style_available(family, True, True)
        i_avail = self.catalog.style_available(family, False, True) or self.catalog.style_available(family, True, True)
        if not b_avail:
            if self.chk_bold.isChecked():
                self.chk_bold.blockSignals(True)
                self.chk_bold.setChecked(False)
                self.chk_bold.blockSignals(False)
            self.chk_bold.setEnabled(False)
            self.chk_bold.setToolTip(trf("该字体没有独立的粗体字形，可改用黑体、微软雅黑等字体"))
        else:
            self.chk_bold.setEnabled(True)
            self.chk_bold.setToolTip(trf("使用该字体的粗体字形"))
        if not i_avail:
            if self.chk_italic.isChecked():
                self.chk_italic.blockSignals(True)
                self.chk_italic.setChecked(False)
                self.chk_italic.blockSignals(False)
            self.chk_italic.setEnabled(False)
            self.chk_italic.setToolTip(trf("该字体没有独立的斜体字形"))
        else:
            self.chk_italic.setEnabled(True)
            self.chk_italic.setToolTip(trf("使用该字体的斜体字形"))

    def _refresh_note(self) -> None:
        if self.is_new:
            fam = self.catalog.families.get(self._family())
            if fam is not None and not fam.cjk and has_cjk(self.editor.toPlainText()):
                self.note_label.setText(trf("提示：所选字体不含中文字形，含中文的文字将自动改用「微软雅黑」显示。"))
            else:
                self.note_label.setText(self.auto_note)
            return
        changed = (
            self._family() != self.auto_family
            or self.chk_bold.isChecked() != self.auto_bold
            or self.chk_italic.isChecked() != self.auto_italic
        )
        if changed:
            style = self.catalog.display(self._family())
            if self.chk_bold.isChecked():
                style += trf(" · 粗体")
            if self.chk_italic.isChecked():
                style += trf(" · 斜体")
            if self.block is not None and self.block.kind == "scan":
                self.note_label.setText(trf(f"已手动选择：{style}。扫描件字体匹配仅供参考。"))
            else:
                raw = strip_subset(self.block.raw_font) if self.block is not None else ""
                self.note_label.setText(trf(f"已手动选择：{style}（原字体：{raw or '未知'}）。"))
        else:
            self.note_label.setText(self.auto_note)

    def _update_ok_enabled(self) -> None:
        if self.is_new:
            self.btn_ok.setEnabled(bool(self.editor.toPlainText().strip()))
        else:
            self.btn_ok.setEnabled(True)

    def _update_preview(self, *args) -> None:
        self.preview.set_state(
            text=self.editor.toPlainText(),
            family_key=self._family(),
            font_size=float(self.size_spin.value()),
            color=tuple(self._color),
            bold=self.chk_bold.isChecked(),
            italic=self.chk_italic.isChecked(),
            align=str(self.align_combo.currentData() or "left"),
            wrap=self.chk_wrap.isChecked(),
            auto_fit=self.chk_fit.isChecked(),
        )

    # ---------- Events ----------
    def _on_text_changed(self) -> None:
        self._update_ok_enabled()
        self._refresh_note()
        self._update_preview()

    def _on_font_changed(self, *args) -> None:
        if self._initializing:
            return
        self._sync_style_controls()
        self._refresh_note()
        self._update_preview()

    def _on_style_toggled(self, *args) -> None:
        if self._initializing:
            return
        self._refresh_note()
        self._update_preview()

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(QColor(*self._color), self, trf("选择文字颜色"))
        if c.isValid():
            self._color = (c.red(), c.green(), c.blue())
            self._paint_color_button()
            self._update_preview()

    def _accept(self) -> None:
        text = self.editor.toPlainText().replace("\r\n", "\n").replace("\r", "\n")
        if self.is_new and not text.strip():
            QMessageBox.information(self, trf("提示"), trf("请输入文字内容。"))
            self.editor.setFocus()
            return
        if not self.is_new and not text.strip():
            ret = QMessageBox.question(
                self,
                trf("删除文字"),
                trf("新文字为空，确定要删除这段文字吗？\n删除后可以通过“撤销”恢复。"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
        op = self.base_op.copy()
        # Remove extra trailing blank lines; keep leading indentation
        cleaned = text.rstrip("\n") if text.strip() else ""
        op.new_text = cleaned
        op.font_family = self._family()
        op.bold = self.chk_bold.isChecked()
        op.italic = self.chk_italic.isChecked()
        op.font_size = float(self.size_spin.value())
        op.color = tuple(self._color)  # type: ignore[assignment]
        op.align = str(self.align_combo.currentData() or "left")
        op.auto_fit = self.chk_fit.isChecked()
        op.wrap = self.chk_wrap.isChecked()
        if self.is_new:
            op.is_new = True
            op.origin = None
            op.padding = 2.0
            op.angle = 0.0
        self._result_op = op
        self.accept()

    def reject(self) -> None:
        self._result_op = None
        super().reject()

    def result_op(self) -> Optional[EditOp]:
        return self._result_op
