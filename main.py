"""Entry point for the PDF text editor."""
from __future__ import annotations
from pdf_editor.i18n import trf

import os
import sys
import tempfile
import traceback


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


def _error_log_path() -> str:
    return os.path.join(tempfile.gettempdir(), "pdf_editor_error.log")


def main() -> None:
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from pdf_editor import APP_NAME, i18n
    from pdf_editor.ui.main_window import MainWindow
    from pdf_editor.ui.theme import APP_QSS

    raw_args = sys.argv[1:]
    smoke = "--smoke-test" in raw_args
    smoke_chat = "--smoke-chat" in raw_args
    smoke_log_path = ""
    if "--smoke-log" in raw_args:
        idx = raw_args.index("--smoke-log")
        if idx + 1 < len(raw_args):
            smoke_log_path = raw_args[idx + 1]
    skip_next = False
    paths: list[str] = []
    for i, arg in enumerate(raw_args):
        if skip_next:
            skip_next = False
            continue
        if arg == "--smoke-log":
            skip_next = True
            continue
        if not arg.startswith("--"):
            paths.append(arg)

    def smoke_log(message: str) -> None:
        if not smoke_log_path:
            return
        try:
            with open(smoke_log_path, "a", encoding="utf-8") as fh:
                fh.write(message + "\n")
        except Exception:
            pass

    def excepthook(exc_type, exc_value, exc_tb):
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        try:
            with open(_error_log_path(), "a", encoding="utf-8") as fh:
                fh.write(text + "\n")
        except Exception:
            pass
        smoke_log("ERROR:\n" + text)
        if not smoke and QApplication.instance() is not None:
            try:
                QMessageBox.critical(None, trf("程序出错"), trf(f"发生未预期的错误：\n{exc_value}\n\n详细信息已写入：\n{_error_log_path()}"))
            except Exception:
                pass

    sys.excepthook = excepthook

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("LocalPDFTools")
    app.setStyle("Fusion")
    font = QFont("Microsoft YaHei UI")
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(APP_QSS)
    icon_path = resource_path(os.path.join("assets", "app.ico"))
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    smoke_log("boot: " + (" ".join(raw_args) if raw_args else "(no args)"))

    initial_path = paths[0] if paths else None
    window = MainWindow(initial_path=initial_path)
    window.show()
    smoke_log("window-shown")
    smoke_log(f"i18n={i18n.get_language()} title={window.windowTitle()} lang_btn={window.btn_lang.text()}")

    if smoke:
        # Post-packaging self-test: start, optionally load a sample PDF, then close the window normally (waits for OCR / AI threads to finish)
        delay = 12000 if initial_path else 700

        def _report(tag: str = "loaded"):
            if window.session is not None:
                info = window.session.page_info(0)
                smoke_log(
                    f"{tag}: pages={window.session.page_count} page0_kind={info.kind} "
                    f"ocr_loaded={info.ocr_loaded} blocks={len(info.blocks)}"
                )
            else:
                smoke_log(f"{tag}: none initial={initial_path}")

        def _chat_report(tag: str):
            panel = window.chat_panel
            info = panel._info or {}
            smoke_log(
                f"{tag}: state={panel._state} mcp={info.get('mcp_status')} version={info.get('version')} "
                f"model={info.get('model')} models={panel.model_combo.count()} sessions={len(panel._sessions)}"
            )

        def _open_chat(tries: int = 0):
            if window.session is None:
                if tries < 30:
                    QTimer.singleShot(150, lambda: _open_chat(tries + 1))
                return
            window.btn_chat.setChecked(True)
            smoke_log("chat-opening")

        def _finish():
            _report("closing")
            if smoke_chat and initial_path:
                _chat_report("closing-chat")
            window.close()

        QTimer.singleShot(2500 if initial_path else 300, lambda: _report("loaded"))
        if initial_path:
            QTimer.singleShot(6500, lambda: _report("progress"))
            QTimer.singleShot(10500, lambda: _report("progress"))
        if smoke_chat and initial_path:
            QTimer.singleShot(500, _open_chat)
            QTimer.singleShot(5000, lambda: _chat_report("chat-progress"))
            QTimer.singleShot(9500, lambda: _chat_report("chat"))
        QTimer.singleShot(delay, _finish)

    code = app.exec()
    smoke_log(f"exit: {code}")
    # closeEvent has cleaned up threads when the window closes; ensure non-zero error codes are visible
    sys.exit(code)


if __name__ == "__main__":
    main()
