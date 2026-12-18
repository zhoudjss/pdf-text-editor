"""In-process MCP service (Streamable HTTP): exposes the editor's PDF tools to local OpenCode."""
from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional
from urllib.parse import urlparse

from .. import __version__
from .mcp_schema import INSTRUCTIONS, TOOL_NAMES, TOOLS

SERVER_INFO_NAME = "pdf-editor-live"
SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
PREFERRED_PROTOCOL = "2025-06-18"
MAX_BODY_BYTES = 4 * 1024 * 1024

Dispatcher = Callable[[str, dict[str, Any]], tuple[str, bool]]


class _BridgeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, server_address, handler, dispatcher: Dispatcher, token: str, debug: bool = False):
        super().__init__(server_address, handler)
        self.dispatcher = dispatcher
        self.token = token
        self.debug = debug

    def handle_error(self, request, client_address) -> None:
        # OpenCode may send RST directly when closing a connection; this is normal, so do not print a stack trace
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
            return
        super().handle_error(request, client_address)


class _McpHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: _BridgeHTTPServer  # type: ignore[assignment]

    # ---------- Basic Responses ----------
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        if getattr(self.server, "debug", False):
            print("[mcp-bridge]", fmt % args)

    def _send_json(self, status: int, payload: Any, extra_headers: Optional[dict[str, str]] = None) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _send_empty(self, status: int, extra_headers: Optional[dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()

    def _authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        expected = self.server.token
        return bool(token) and bool(expected) and hmac.compare_digest(token, expected)

    def _path(self) -> str:
        return urlparse(self.path).path.rstrip("/") or "/"

    def _read_json(self) -> tuple[Optional[Any], Optional[str]]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None, "invalid Content-Length"
        if length < 0 or length > MAX_BODY_BYTES:
            return None, "request body too large"
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return None, "empty request body"
        try:
            return json.loads(raw.decode("utf-8")), None
        except Exception as exc:
            return None, f"invalid JSON: {exc}"

    # ---------- HTTP Methods ----------
    def do_GET(self) -> None:  # noqa: N802
        path = self._path()
        if path == "/health":
            self._send_json(200, {"ok": True, "server": SERVER_INFO_NAME, "app_pid": os.getpid(), "tools": len(TOOLS)})
            return
        if path == "/mcp":
            if not self._authorized():
                self._send_json(401, {"error": "unauthorized"})
                return
            # This service only uses POST returning JSON; it does not need a server-push GET SSE stream
            self._send_json(405, {"error": "method not allowed; use POST /mcp"}, {"Allow": "POST, DELETE"})
            return
        self._send_json(404, {"error": "not found"})

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send_empty(204, {"Allow": "POST, GET, DELETE, OPTIONS"})

    def do_DELETE(self) -> None:  # noqa: N802
        path = self._path()
        if path == "/mcp":
            if not self._authorized():
                self._send_json(401, {"error": "unauthorized"})
                return
            self._send_empty(204)
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self._path()
        if path != "/mcp":
            self._send_json(404, {"error": "not found"})
            return
        if not self._authorized():
            self._send_json(401, {"error": "unauthorized"})
            return
        message, err = self._read_json()
        if err is not None:
            self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {err}"}})
            return
        if isinstance(message, list):
            # Support JSON-RPC batch requests (not currently used by MCP; handled simply)
            responses = []
            for item in message:
                resp = self._handle_message(item)
                if resp is not None:
                    responses.append(resp)
            if responses:
                self._send_json(200, responses)
            else:
                self._send_empty(202)
            return
        if not isinstance(message, dict):
            self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}})
            return
        response = self._handle_message(message)
        if response is None:
            self._send_empty(202)
        else:
            self._send_json(200, response)

    # ---------- JSON-RPC / MCP ----------
    @staticmethod
    def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def _handle_message(self, message: Any) -> Optional[dict[str, Any]]:
        if not isinstance(message, dict):
            return self._error(None, -32600, "Invalid Request")
        method = message.get("method")
        req_id = message.get("id")
        is_notification = "id" not in message
        params = message.get("params") if isinstance(message.get("params"), dict) else {}
        if not isinstance(method, str):
            if is_notification:
                return None
            return self._error(req_id, -32600, "Invalid Request")

        # Notification messages (without an id) require no response
        if is_notification or method.startswith("notifications/"):
            return None

        if method == "initialize":
            requested = params.get("protocolVersion")
            protocol = requested if requested in SUPPORTED_PROTOCOLS else PREFERRED_PROTOCOL
            result = {
                "protocolVersion": protocol,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_INFO_NAME, "title": "PDF Text Editor", "version": __version__},
                "instructions": INSTRUCTIONS,
            }
            return self._result(req_id, result)

        if method == "ping":
            return self._result(req_id, {})

        if method == "tools/list":
            return self._result(req_id, {"tools": TOOLS})

        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments")
            if not isinstance(name, str) or not name:
                return self._error(req_id, -32602, "Invalid params: missing tool name")
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return self._error(req_id, -32602, "Invalid params: arguments must be an object")
            bare = name[len("pdf_editor_live_"):] if name.startswith("pdf_editor_live_") else name
            if bare not in TOOL_NAMES:
                return self._error(req_id, -32602, f"Unknown tool: {name}")
            try:
                text, is_error = self.server.dispatcher(bare, arguments)
            except Exception as exc:
                traceback.print_exc()
                text, is_error = json.dumps(
                    {"ok": False, "error": f"Tool execution error: {type(exc).__name__}: {exc}"}, ensure_ascii=False
                ), True
            result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
            if is_error:
                result["isError"] = True
            return self._result(req_id, result)

        # Unknown methods, including new protocol probes (server/discover etc.): return Method not found so the client falls back to the classic handshake
        return self._error(req_id, -32601, f"Method not found: {method}")


class McpBridgeServer:
    """MCP HTTP service running in a background thread."""

    def __init__(self, dispatcher: Dispatcher, token: str, debug: bool = False) -> None:
        self.dispatcher = dispatcher
        self.token = token
        self.debug = debug
        self._httpd: Optional[_BridgeHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: Optional[int] = None

    def start(self, preferred_port: int) -> int:
        last_error: Optional[Exception] = None
        for port in (int(preferred_port), 0):
            try:
                httpd = _BridgeHTTPServer(("127.0.0.1", port), _McpHandler, self.dispatcher, self.token, self.debug)
            except OSError as exc:
                last_error = exc
                continue
            self._httpd = httpd
            self.port = int(httpd.server_address[1])
            thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.2}, name="pdf-mcp-http", daemon=True)
            thread.start()
            self._thread = thread
            return self.port
        raise RuntimeError(f"Failed to start local MCP server: {last_error}")

    def stop(self) -> None:
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=2.0)
            except Exception:
                pass
