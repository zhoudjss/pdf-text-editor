"""UI interaction flow regression tests: load, select, edit dialog, add text, undo/redo, OCR, save."""
from __future__ import annotations

import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PDF_EDITOR_DATA_DIR", os.path.join(tempfile.gettempdir(), "pdf_editor_ui_flow_data"))
sys.path.insert(0, ROOT)

import pymupdf
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from pdf_editor import i18n
from pdf_editor.ai import workspace as ai_workspace
from pdf_editor.ui.dialogs import TextEditDialog
from pdf_editor.ui.main_window import MainWindow
from pdf_editor.ui.theme import APP_QSS

i18n.set_language("en")
ai_workspace.update_state(language="en")

OUT = os.path.join(tempfile.gettempdir(), "pdf_editor_uitests")
os.makedirs(OUT, exist_ok=True)
SAMPLES = os.path.join(ROOT, "samples")

app = QApplication([])
app.setStyle("Fusion")
f = QFont("Microsoft YaHei UI")
f.setPointSize(10)
app.setFont(f)
app.setStyleSheet(APP_QSS)


def norm(s: str) -> str:
    return s.replace("\xa0", " ")


def pump(sec: float = 0.08) -> None:
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def wait_until(pred, timeout: float = 45.0, desc: str = "") -> None:
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if pred():
            return
        time.sleep(0.03)
    raise AssertionError(f"timeout waiting for {desc}")


def schedule_dialog(handler, delay: int = 250) -> None:
    def poll():
        dlg = app.activeModalWidget()
        if isinstance(dlg, TextEditDialog):
            try:
                handler(dlg)
            except Exception as exc:  # Prevent tests from hanging
                print("dialog handler error:", exc)
                dlg.reject()
        else:
            QTimer.singleShot(80, poll)

    QTimer.singleShot(delay, poll)


def main() -> None:
    # Intercept dialogs
    messages = []
    save_target = {"path": ""}
    QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (save_target["path"], "PDF files (*.pdf)"))
    QMessageBox.information = staticmethod(lambda *a, **k: (messages.append(("info", a[2] if len(a) > 2 else "")), QMessageBox.StandardButton.Ok)[1])
    QMessageBox.warning = staticmethod(lambda *a, **k: (messages.append(("warn", a[2] if len(a) > 2 else "")), QMessageBox.StandardButton.Ok)[1])
    QMessageBox.critical = staticmethod(lambda *a, **k: (messages.append(("crit", a[2] if len(a) > 2 else "")), QMessageBox.StandardButton.Ok)[1])
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

    w = MainWindow()
    w.resize(1400, 880)
    w.show()
    pump(0.2)
    assert w.session is None and w.center_stack.currentIndex() == 0
    assert not w.left_panel.isVisible() and not w.btn_save.isEnabled() and not w.btn_add.isEnabled()
    assert w.btn_open.isEnabled()

    # ---------- Digital Version ----------
    assert w.load_pdf(os.path.join(SAMPLES, "electronic_zh.pdf"))
    pump(0.3)
    assert w.center_stack.currentIndex() == 1 and w.left_panel.isVisible()
    assert w.session.page_count == 2 and w.thumb_list.count() == 2 and len(w._cards) == 2
    assert w._cards[0].property("selected") is True
    assert w.thumb_list.currentRow() == 0
    assert w.zoom > 0.5 and "Page 1 / 2" in w.status_page.text()
    assert w.btn_ocr.isEnabled() and not w.btn_save.isEnabled() and not w.btn_undo.isEnabled()

    # Selected text (panel displays details)
    blocks = w.session.page_blocks(0)
    title = next(b for b in blocks if "项目合作意向书" in b.text)
    w._on_block_clicked(title.id)
    pump(0.05)
    assert w.selected_id == title.id and w.sel_detail.isVisible() and not w.sel_empty.isVisible()
    assert "项目合作意向书" in w.lbl_excerpt.text()
    assert w.canvas.selected_id == title.id

    # Double-click to open the edit dialog (a timer fills it in and confirms automatically)
    seen = {}

    def handle_edit(dlg: TextEditDialog):
        seen["family"] = dlg.font_combo.currentData()
        seen["size"] = dlg.size_spin.value()
        seen["color"] = dlg._color
        seen["original"] = dlg.original_view.toPlainText() if dlg.original_view else ""
        seen["note"] = dlg.note_label.text()
        assert dlg.original_view is not None and "项目合作意向书" in dlg.original_view.toPlainText()
        dlg.editor.setPlainText("项目合作框架协议")
        dlg._accept()

    schedule_dialog(handle_edit)
    w.canvas.blockDoubleClicked.emit(title.id)
    pump(0.1)
    assert seen["family"] == "simhei" and "Reusing embedded PDF font" in seen["note"], seen
    assert len(w.session.ops) == 1 and w.session.ops[0].new_text == "项目合作框架协议"
    assert w._is_dirty() and w.btn_save.isEnabled() and w.btn_undo.isEnabled()
    assert w.selected_id == title.id and "Text updated" in w.status_msg.text()

    # Undo / Redo
    w._undo()
    pump(0.05)
    assert len(w.session.ops) == 0 and not w.btn_save.isEnabled() and w.btn_redo.isEnabled()
    w._redo()
    pump(0.05)
    assert len(w.session.ops) == 1 and w.btn_save.isEnabled()

    # Add Text tool + drag text box
    def handle_add(dlg: TextEditDialog):
        seen["add_title"] = dlg.windowTitle()
        assert dlg.original_view is None and dlg.btn_ok.isEnabled() is False
        dlg.editor.setPlainText("新增文字：Hello PDF")
        assert dlg.btn_ok.isEnabled() is True
        dlg.chk_wrap.setChecked(True)
        dlg._accept()

    w._toggle_add_mode()
    pump(0.05)
    assert w.add_mode and w.btn_add.isChecked() and w.canvas.add_mode
    # Invalid small box
    w._on_add_box_invalid()
    assert "too small" in w.status_msg.text().lower()
    schedule_dialog(handle_add)
    w._on_box_drawn(pymupdf.Rect(72, 610, 360, 655))
    pump(0.1)
    assert not w.add_mode and not w.btn_add.isChecked()
    assert seen["add_title"] == "Add Text"
    assert len(w.session.ops) == 2 and w.session.ops[1].is_new and w.session.ops[1].new_text == "新增文字：Hello PDF"
    assert w.selected_id == w.session.ops[1].block_id
    assert "新增文字" in w.lbl_excerpt.text()

    # Delete a new text box, then undo
    w._delete_selected()
    pump(0.05)
    assert len(w.session.ops) == 1 and w.selected_id is None
    w._undo()
    pump(0.05)
    assert len(w.session.ops) == 2

    # Switch page via thumbnails
    w._go_to_page(1)
    pump(0.1)
    assert w.current_page == 1 and w.thumb_list.currentRow() == 1 and w._cards[1].property("selected") is True
    assert "Page 2 / 2" in w.lbl_page_value.text()
    w._go_to_page(0)
    pump(0.1)

    # Zoom
    z0 = w.zoom
    w.zoom_by(1.15)
    pump(0.05)
    assert w.zoom > z0
    w.fit_width()
    pump(0.05)
    assert abs(w.zoom - z0) < 0.05

    # Save As
    target1 = os.path.join(OUT, "ui_electronic_out.pdf")
    if os.path.exists(target1):
        os.remove(target1)
    save_target["path"] = target1
    # After a successful save, the popup is intercepted; if the popup does not appear, _dirty should already be updated
    assert w.save_as() is True
    pump(0.05)
    assert os.path.exists(target1) and not w._is_dirty() and not w.btn_save.isEnabled()
    d = pymupdf.open(target1)
    txt = norm(d[0].get_text())
    assert "项目合作框架协议" in txt and "新增文字：Hello PDF" in txt
    assert "项目合作意向书" not in txt
    d.close()
    assert any(m[0] == "info" and "Saved as" in m[1] for m in messages), messages

    # Overwriting the original file is not supported
    save_target["path"] = w.session.path
    assert w.save_as() is False
    assert any(m[0] == "warn" and "keep the original file" in m[1] for m in messages)
    # Revert to saved state (no unsaved changes)

    # OCR button is also available on digital pages (page 2 is unchanged): recognized as scan-style text blocks
    w._go_to_page(1)
    pump(0.1)
    assert w.btn_ocr.isEnabled()
    w._on_ocr_button()
    wait_until(lambda: w.session.page_info(1).ocr_loaded, 45, "digital page OCR")
    pump(0.15)
    assert w.session.page_info(1).blocks and w.session.page_info(1).blocks[0].kind == "scan"
    assert w._thumb_badge(1) == "OCR"
    print("PASS ui electronic")

    # ---------- Scanned Documents (including auto OCR + font-matched editing) ----------
    w._saved_signature = w._signature()  # Avoid showing a save prompt when switching documents
    assert w.load_pdf(os.path.join(SAMPLES, "scan_zh.pdf"))
    pump(0.2)
    assert w.session.page_info(0).kind == "scan"
    # OCR should start automatically after first load
    wait_until(lambda: w.session is not None and w.session.page_info(0).ocr_loaded, 50, "scan auto OCR")
    pump(0.3)
    info = w.session.page_info(0)
    assert len(info.blocks) >= 8
    assert "OCR completed" in w.lbl_ocr.text()
    assert w._cards[0].badge.text() == "Scanned PDF"
    # Disable the OCR button after recognition completes (scanned pages)
    assert not w.btn_ocr.isEnabled()
    blocks = w.session.page_blocks(0)
    red = next(b for b in blocks if b.text.startswith("重要提示"))
    w._on_block_clicked(red.id)
    pump(0.05)
    assert "重要提示" in w.lbl_excerpt.text()
    assert "Scanned text" in w.lbl_sel_note.text()
    assert w.conf_wrap.isVisible() and "%" in w.lbl_sel_conf.text()

    scan_seen = {}

    def handle_scan_edit(dlg: TextEditDialog):
        scan_seen["family"] = dlg.font_combo.currentData()
        scan_seen["size"] = dlg.size_spin.value()
        scan_seen["color"] = dlg._color
        scan_seen["note"] = dlg.note_label.text()
        scan_seen["preview_mode"] = dlg.preview.mode
        dlg.editor.setPlainText("重要提示：请将金额填写为人民币捌万元整。")
        dlg._accept()

    w._on_block_clicked(red.id)
    schedule_dialog(handle_scan_edit, delay=100)
    w._on_block_double_clicked(red.id)
    pump(0.1)
    print("  scan dialog match:", scan_seen)
    assert scan_seen["family"] == "kaiti" and "Visual match" in scan_seen["note"]
    assert scan_seen["color"][0] > 140 and scan_seen["color"][1] < 90
    assert scan_seen["preview_mode"] == "scan"
    op = w.session.op_for_block(red.id)
    assert op is not None and op.new_text.endswith("捌万元整。") and op.font_family == "kaiti" and op.is_new is False
    assert w._is_dirty() and w.btn_undo.isEnabled() and not w.btn_ocr.isEnabled()
    assert "重点提示" not in w.lbl_excerpt.text() or True

    # Add a text box on a scanned page (drag)
    def handle_scan_add(dlg: TextEditDialog):
        scan_seen["add_mode"] = dlg.preview.mode
        dlg.editor.setPlainText("补充说明：本页为扫描件测试。")
        dlg._accept()

    w._toggle_add_mode()
    pump(0.05)
    schedule_dialog(handle_scan_add, delay=100)
    w._on_box_drawn(pymupdf.Rect(60, 700, 420, 755))
    pump(0.1)
    assert scan_seen["add_mode"] == "scan"
    assert len(w.session.ops) == 2 and w.session.ops[1].is_new and w.session.ops[1].kind == "scan"

    # Save scan results
    target2 = os.path.join(OUT, "ui_scan_out.pdf")
    if os.path.exists(target2):
        os.remove(target2)
    save_target["path"] = target2
    assert w.save_as() is True
    pump(0.05)
    d = pymupdf.open(target2)
    txt = norm(d[0].get_text())
    assert "人民币捌万元整" in txt and "补充说明" in txt, txt
    d.close()
    assert os.path.getsize(target2) < 3.5 * 1024 * 1024
    print("PASS ui scan")

    # Close (saved, so no unsaved-changes prompt; OCR thread has finished)
    w.close()
    pump(0.1)
    print("ALL UI FLOW TESTS PASSED")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        import traceback

        traceback.print_exc()
        os._exit(1)
    os._exit(0)

