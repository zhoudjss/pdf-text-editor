"""PDF editor model selection and Chinese/English switching tests (offline, no connection to real OpenCode)."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(tempfile.gettempdir(), "pdf_editor_i18n_models_test")
shutil.rmtree(DATA, ignore_errors=True)
os.environ["PDF_EDITOR_DATA_DIR"] = DATA
sys.path.insert(0, ROOT)

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont

from pdf_editor import i18n
from pdf_editor.ai.chat_panel import ChatPanel
from pdf_editor.ai.opencode_client import OpenCodeClient
from pdf_editor.ui.theme import APP_QSS

APP = QApplication([])
APP.setStyle("Fusion")
APP.setFont(QFont("Microsoft YaHei UI", 10))
APP.setStyleSheet(APP_QSS)


def pump(sec: float = 0.05) -> None:
    end = time.time() + sec
    while time.time() < end:
        APP.processEvents()
        time.sleep(0.015)


def test_client_model_api() -> None:
    client = OpenCodeClient("http://127.0.0.1:1", "Basic test")
    calls = {}

    def fake_request(method, path, params=None, body=None, timeout=30.0):
        calls["last"] = (method, path, params, body)
        if path == "/api/model":
            return {
                "data": [
                    {"id": "a", "providerID": "p1", "name": "Model A", "type": "chat", "variants": [{"id": "low"}, {"id": "high"}], "enabled": True},
                    {"id": "a", "providerID": "p1", "name": "Dup", "type": "chat"},
                    {"id": "embed", "providerID": "p1", "name": "Embed", "type": "embedding"},
                    {"id": "b", "providerID": "p2", "name": "Model B", "type": "chat", "enabled": False},
                    {"id": "c", "providerID": "p3", "name": "Model C", "type": "chat"},
                ]
            }
        return {"data": {"ok": True}}

    client.request = fake_request  # type: ignore[method-assign]
    models = client.list_models("/tmp/ws")
    assert len(models) == 2, models
    assert models[0]["id"] == "a" and models[0]["providerID"] == "p1" and models[0]["variants"] == ["low", "high"]
    assert models[1]["id"] == "c" and models[1]["providerID"] == "p3"
    assert calls["last"][2] == {"directory": "/tmp/ws"}
    client.set_session_model("ses_1", "p1", "a", "high")
    method, path, _params, body = calls["last"]
    assert method == "POST" and path == "/api/session/ses_1/model"
    assert body == {"model": {"id": "a", "providerID": "p1", "variant": "high"}}, body
    client.set_session_model("ses_1", "p1", "a", "")
    assert calls["last"][3] == {"model": {"id": "a", "providerID": "p1"}}
    print("client model API ok")


def test_chat_panel_model_and_i18n() -> None:
    old_lang = i18n.get_language()
    try:
        i18n.set_language("zh")
        panel = ChatPanel()
        panel.resize(410, 840)
        got = []
        panel.setModelRequested.connect(lambda m: got.append(m))
        panel.apply_state("ready", "")
        models = [
            {"id": "m1", "providerID": "p1", "name": "Model One", "variants": ["low", "high"]},
            {"id": "m2", "providerID": "p2", "name": "Model Two", "variants": []},
        ]
        panel.on_models_changed(models)
        assert panel.model_combo.count() == 3
        assert panel.model_combo.itemText(0) == "跟随 OpenCode 默认"
        assert "Model One" in panel.model_combo.itemText(1) and "p1" in panel.model_combo.itemText(1)
        panel.on_current_model_changed({"providerID": "p1", "id": "m1", "name": "Model One", "variant": "low"})
        assert panel.model_combo.currentIndex() == 1
        assert panel.variant_combo.count() == 3 and panel.variant_combo.currentData() == "low"
        assert panel.variant_combo.isEnabled()
        panel._on_model_activated(2)
        assert got[-1] == {"providerID": "p2", "id": "m2", "variant": ""}, got
        panel.on_current_model_changed({"providerID": "p2", "id": "m2", "name": "Model Two", "variant": ""})
        assert panel.variant_combo.count() == 1 and not panel.variant_combo.isEnabled()
        panel._on_model_activated(1)
        assert got[-1] == {"providerID": "p1", "id": "m1", "variant": ""}
        panel.on_current_model_changed({"providerID": "p1", "id": "m1", "name": "Model One", "variant": ""})
        hi = panel.variant_combo.findData("high")
        panel._on_variant_activated(hi)
        assert got[-1] == {"providerID": "p1", "id": "m1", "variant": "high"}
        panel._on_model_activated(0)
        assert got[-1] is None
        panel.show()
        pump(0.05)
        # Chinese/English switching (retranslate existing windows in real time + new controls use the current language)
        i18n.set_language("en")
        i18n.retranslate_widget_tree(panel)
        assert panel.btn_new.text() == "New chat", panel.btn_new.text()
        assert panel.btn_send.text() == "Send", panel.btn_send.text()
        assert panel.model_combo.itemText(0) == "Follow OpenCode default", panel.model_combo.itemText(0)
        i18n.set_language("zh")
        i18n.retranslate_widget_tree(panel)
        assert panel.btn_new.text() == "新对话" and panel.btn_send.text() == "发送"
        assert panel.model_combo.itemText(0) == "跟随 OpenCode 默认"
        panel.close()
        pump(0.05)
    finally:
        i18n.set_language(old_lang)
    print("chat panel model & i18n ok")


def test_main_window_language_toggle() -> None:
    from pdf_editor.ai import workspace
    from pdf_editor.ui.main_window import MainWindow

    old_lang = i18n.get_language()
    try:
        i18n.set_language("zh")
        workspace.update_state(language="zh")
        w = MainWindow()
        w.show()
        pump(0.1)
        assert w.windowTitle() == "PDF 文字编辑器" and w.btn_open.text() == "打开"
        assert w.btn_lang.text() == "EN"
        w.btn_lang.click()
        pump(0.1)
        assert w.windowTitle() == "PDF Text Editor" and w.btn_open.text() == "Open", (w.windowTitle(), w.btn_open.text())
        assert w.btn_chat.text() == "AI Assistant" and w.btn_lang.text() == "中文"
        assert workspace.load_state().get("language") == "en"
        w.close()
        pump(0.05)
        # Remains in English after reopening
        w2 = MainWindow()
        w2.show()
        pump(0.1)
        assert w2.windowTitle() == "PDF Text Editor" and w2.btn_lang.text() == "中文"
        w2.btn_lang.click()
        pump(0.1)
        assert w2.windowTitle() == "PDF 文字编辑器" and w2.btn_open.text() == "打开"
        assert workspace.load_state().get("language") == "zh"
        w2.close()
        pump(0.05)
    finally:
        i18n.set_language(old_lang)
    print("main window language toggle ok")


def main() -> None:
    test_client_model_api()
    test_chat_panel_model_and_i18n()
    test_main_window_language_toggle()
    print("ALL I18N/MODEL TESTS PASSED")


if __name__ == "__main__":
    main()
