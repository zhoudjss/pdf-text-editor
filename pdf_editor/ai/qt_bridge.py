"""Safely queue MCP tool calls from the background HTTP thread for execution on the Qt main thread."""
from __future__ import annotations

import json
import threading
from typing import Any

from PySide6.QtCore import QObject, Signal


class ToolRequestEmitter(QObject):
    # (tool name, {"arguments": dict, "event": threading.Event, "result": (text, is_error), "timed_out": bool})
    request = Signal(str, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

    def invoke_from_thread(self, name: str, arguments: dict[str, Any], timeout: float = 150.0) -> tuple[str, bool]:
        """Called from the HTTP thread: emit a queue signal and block until the main thread finishes processing."""
        payload: dict[str, Any] = {
            "arguments": arguments,
            "event": threading.Event(),
            "result": None,
            "timed_out": False,
        }
        self.request.emit(name, payload)
        if not payload["event"].wait(timeout):
            payload["timed_out"] = True
            return (
                json.dumps(
                    {"ok": False, "error": "The PDF editor is busy (a dialog may be open or a page is being processed). Please try again later."},
                    ensure_ascii=False,
                ),
                True,
            )
        result = payload.get("result")
        if isinstance(result, tuple) and len(result) == 2:
            return result  # type: ignore[return-value]
        return json.dumps({"ok": False, "error": "The tool returned no result."}, ensure_ascii=False), True
