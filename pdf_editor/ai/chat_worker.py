"""AI assistant background worker thread: discovers local OpenCode, maintains sessions, handles streaming events, message snapshots, and permission requests."""
from __future__ import annotations
from ..i18n import trf

import queue
import threading
import time
import traceback
from typing import Any, Optional

from PySide6.QtCore import QThread, Signal

from . import workspace
from .opencode_client import (
    OpenCodeAPIError,
    OpenCodeClient,
    OpenCodeError,
    OpenCodeEventStream,
    OpenCodeUnavailable,
    discover_opencode,
)

SERVER_NAME = workspace.SERVER_NAME


class ChatWorker(QThread):
    stateChanged = Signal(str, str)  # connecting | ready | unavailable | error, detail
    infoChanged = Signal(object)  # dict: version, model, mcp_status, session_id, title, workspace
    modelsChanged = Signal(object)  # list[dict]: id/providerID/name/variants
    currentModelChanged = Signal(object)  # dict or None
    sessionsChanged = Signal(object)  # list of {id,title,updated,current}
    messagesChanged = Signal(object)  # raw messages newest-first
    permissionsChanged = Signal(object)  # list of normalized permission request dicts
    busyChanged = Signal(bool)
    liveTextUpdated = Signal(str, str)  # assistantMessageID, full live text
    liveTextCleared = Signal()
    errorOccurred = Signal(str)

    def __init__(self, workspace_dir: str, parent=None) -> None:
        super().__init__(parent)
        self.workspace_dir = workspace_dir
        self._queue: "queue.Queue[tuple[str, dict[str, Any]]]" = queue.Queue()
        self._stop_requested = False
        self.client: Optional[OpenCodeClient] = None
        self.session_id: Optional[str] = None
        self.busy = False
        self._send_started_ms = 0
        self._last_refresh = 0.0
        self._refresh_due = False
        self._live: dict[str, dict[int, str]] = {}
        self._stream: Optional[OpenCodeEventStream] = None
        self._sse_connected = False
        self._last_error = ""
        self._last_error_time = 0.0
        self._info: dict[str, Any] = {}
        self._models: list[dict[str, Any]] = []
        self._selected_model: Optional[dict[str, Any]] = None
        self._current_model: Optional[dict[str, Any]] = None
        self._model_warning = ""

    # ------------------------------------------------------------------
    # Called from the UI thread
    # ------------------------------------------------------------------
    def post(self, command: str, **payload: Any) -> None:
        self._queue.put((command, payload))

    def reconnect(self) -> None:
        self.post("reconnect")

    def new_session(self) -> None:
        self.post("new_session")

    def switch_session(self, session_id: str) -> None:
        self.post("switch_session", session_id=session_id)

    def send(self, text: str) -> None:
        self.post("send", text=text)

    def set_model(self, model: Optional[dict[str, Any]]) -> None:
        self.post("set_model", model=model)

    def interrupt(self) -> None:
        self.post("interrupt")

    def reply_permission(self, request_id: str, decision: str) -> None:
        self.post("permission_reply", request_id=request_id, decision=decision)

    def refresh_sessions(self) -> None:
        self.post("refresh_sessions")

    def shutdown(self) -> None:
        self._stop_requested = True
        self.post("shutdown")

    # ------------------------------------------------------------------
    # Thread main loop
    # ------------------------------------------------------------------
    def run(self) -> None:  # noqa: D401
        try:
            self._handle_connect()
            while not self._stop_requested:
                try:
                    command, payload = self._queue.get(timeout=0.2)
                except queue.Empty:
                    self._periodic()
                    continue
                if command == "shutdown":
                    break
                try:
                    self._dispatch(command, payload)
                except Exception as exc:
                    traceback.print_exc()
                    self._report_error(trf(f"操作失败：{type(exc).__name__}: {exc}"))
                self._periodic()
        finally:
            self._stop_stream()
            self._stop_requested = True

    def _dispatch(self, command: str, payload: dict[str, Any]) -> None:
        if command == "reconnect":
            self._handle_connect()
        elif command == "new_session":
            self._handle_new_session()
        elif command == "switch_session":
            self._handle_switch_session(str(payload.get("session_id") or ""))
        elif command == "send":
            self._handle_send(str(payload.get("text") or ""))
        elif command == "set_model":
            self._handle_set_model(payload.get("model"))
        elif command == "interrupt":
            self._handle_interrupt()
        elif command == "permission_reply":
            self._handle_permission_reply(str(payload.get("request_id") or ""), str(payload.get("decision") or ""))
        elif command == "refresh_sessions":
            self._emit_sessions()
        elif command == "sse_event":
            self._handle_sse_event(payload.get("event") or {})
        elif command == "sse_state":
            self._handle_sse_state(bool(payload.get("connected")), str(payload.get("message") or ""))
        elif command == "refresh_snapshot":
            self._refresh_snapshot(force_permissions=True)

    # ------------------------------------------------------------------
    # Connection / Session Management
    # ------------------------------------------------------------------
    def _handle_connect(self) -> None:
        self._stop_stream()
        self.busy = False
        self.session_id = None
        self.client = None
        self._live.clear()
        self._last_error = ""
        self._refresh_due = False
        self._last_refresh = 0.0
        self._sse_connected = False
        self._endpoint_version = ""
        self._models = []
        self._selected_model = None
        self._current_model = None
        self._model_warning = ""
        self.modelsChanged.emit([])
        self.currentModelChanged.emit(None)
        self.stateChanged.emit("connecting", trf("正在连接本机 OpenCode…"))
        try:
            client, endpoint = discover_opencode()
            self.client = client
            self._endpoint_version = str(endpoint.version or "")
            sessions = client.list_sessions(self.workspace_dir, limit=30)
            state = workspace.load_state()
            last_id = state.get("last_session_id")
            session = None
            if isinstance(last_id, str) and last_id:
                for item in sessions:
                    if item.get("id") == last_id:
                        session = item
                        break
            if session is None and sessions:
                session = sessions[0]
            if session is None:
                session = client.create_session(self.workspace_dir, title=trf("PDF 编辑助手"))
            self.session_id = str(session["id"])
            workspace.update_state(last_session_id=self.session_id)

            # Start the SSE event stream
            self._stream = OpenCodeEventStream(
                endpoint.base_url,
                endpoint.auth_header,
                on_event=lambda ev: self._queue.put(("sse_event", {"event": ev})),
                on_state=lambda connected, msg: self._queue.put(("sse_state", {"connected": connected, "message": msg})),
            )
            self._stream.start()

            # Query MCP connection status and retry if needed; if it still fails, trigger a workspace reload once
            mcp_status = self._ensure_mcp_connected(client, allow_reload=True)
            model = self._load_models_and_apply(client, self.session_id)
            self._info = {
                "version": endpoint.version,
                "model": model,
                "mcp_status": mcp_status,
                "session_id": self.session_id,
                "title": str(session.get("title") or trf("新对话")),
                "workspace": self.workspace_dir,
            }
            self.infoChanged.emit(dict(self._info))
            self._emit_sessions()
            messages = self._safe_get_messages()
            self.messagesChanged.emit(messages)
            self.permissionsChanged.emit(self._safe_get_permissions())
            self.busyChanged.emit(False)
            self.liveTextCleared.emit()
            self.stateChanged.emit("ready", "")
            if self._model_warning:
                warning = self._model_warning
                self._model_warning = ""
                self._report_error(warning)
        except OpenCodeUnavailable as exc:
            self._handle_connect_failure(str(exc), "unavailable")
        except OpenCodeAPIError as exc:
            self._handle_connect_failure(trf(f"OpenCode 接口返回错误：{exc.message}"), "error")
        except Exception as exc:
            traceback.print_exc()
            self._handle_connect_failure(trf(f"连接 OpenCode 时出错：{type(exc).__name__}: {exc}"), "error")

    def _handle_connect_failure(self, message: str, state: str) -> None:
        self._stop_stream()
        self.client = None
        self.session_id = None
        self.busy = False
        self.modelsChanged.emit([])
        self.currentModelChanged.emit(None)
        self.infoChanged.emit({})
        self.stateChanged.emit(state, message)

    def _stop_stream(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
        self._sse_connected = False

    def _ensure_mcp_connected(self, client: OpenCodeClient, allow_reload: bool = True) -> str:
        def query() -> str:
            try:
                items = client.list_mcp(self.workspace_dir)
            except OpenCodeError:
                return "unknown"
            for item in items:
                if isinstance(item, dict) and item.get("name") == SERVER_NAME:
                    status = item.get("status")
                    if isinstance(status, dict):
                        return str(status.get("status") or "unknown")
                    return str(status or "unknown")
            return "missing"

        status = query()
        for _ in range(5):
            if status == "connected":
                return status
            time.sleep(0.35)
            status = query()
        if allow_reload and status in ("missing", "failed", "unknown"):
            try:
                client.reload_locations()
            except OpenCodeError:
                return status
            for _ in range(12):
                time.sleep(0.4)
                status = query()
                if status == "connected":
                    return status
        return status

    def _load_model_info(self, client: OpenCodeClient) -> str:
        try:
            model = client.default_model(self.workspace_dir)
        except Exception:
            model = None
        if isinstance(model, dict):
            name = model.get("name") or model.get("id") or model.get("modelID") or ""
            provider = model.get("providerID") or ""
            if name:
                return f"{name}" + (f"（{provider}）" if provider else "")
        return ""

    # ---------------- Model List / Switching ----------------
    @staticmethod
    def _model_display(model: Optional[dict[str, Any]]) -> str:
        if not isinstance(model, dict):
            return ""
        name = str(model.get("name") or model.get("id") or "")
        provider = str(model.get("providerID") or "")
        variant = str(model.get("variant") or "")
        text = name + (f"（{provider}）" if provider else "")
        if variant:
            text += f" · {variant}"
        return text

    def _load_saved_model(self) -> Optional[dict[str, Any]]:
        try:
            state = workspace.load_state()
            m = state.get("ai_model")
            if isinstance(m, dict) and m.get("providerID") and m.get("id"):
                return {
                    "providerID": str(m.get("providerID")),
                    "id": str(m.get("id")),
                    "variant": str(m.get("variant") or ""),
                }
        except Exception:
            pass
        return None

    def _save_selected_model(self, model: Optional[dict[str, Any]]) -> None:
        try:
            if model is None:
                workspace.update_state(ai_model=None)
            else:
                workspace.update_state(
                    ai_model={
                        "providerID": str(model.get("providerID") or ""),
                        "id": str(model.get("id") or ""),
                        "variant": str(model.get("variant") or ""),
                    }
                )
        except Exception:
            pass

    @staticmethod
    def _default_model_dict(client: OpenCodeClient, directory: str) -> Optional[dict[str, Any]]:
        dm: Optional[dict[str, Any]] = None
        for _ in range(4):
            try:
                dm = client.default_model(directory)
            except OpenCodeError:
                dm = None
            if isinstance(dm, dict) and (dm.get("id") or dm.get("modelID")):
                break
            time.sleep(0.25)
        if not isinstance(dm, dict):
            return None
        mid = str(dm.get("id") or dm.get("modelID") or "")
        provider = str(dm.get("providerID") or "")
        if not mid or not provider:
            return None
        return {
            "providerID": provider,
            "id": mid,
            "name": str(dm.get("name") or mid),
            "variant": "",
        }

    def _load_models_and_apply(self, client: OpenCodeClient, session_id: str) -> str:
        models: list[dict[str, Any]] = []
        try:
            models = client.list_models(self.workspace_dir)
        except OpenCodeError:
            models = []
        self._models = models
        self.modelsChanged.emit(list(models))
        saved = self._load_saved_model()
        selected: Optional[dict[str, Any]] = None
        if saved:
            match = next(
                (m for m in models if m.get("providerID") == saved["providerID"] and m.get("id") == saved["id"]),
                None,
            )
            if match is None:
                self._model_warning = trf("上次选择的模型当前不可用，已回退界面默认模型；可在模型列表重新选择。")
            else:
                variant = str(saved.get("variant") or "")
                if variant and variant not in (match.get("variants") or []):
                    variant = ""
                selected = {
                    "providerID": str(match["providerID"]),
                    "id": str(match["id"]),
                    "name": str(match.get("name") or match["id"]),
                    "variant": variant,
                }
                try:
                    client.set_session_model(session_id, selected["providerID"], selected["id"], variant)
                except OpenCodeError as exc:
                    self._report_error(trf(f"切换已保存的模型失败：{exc.message}"))
                    selected = None
        self._selected_model = selected
        if selected is not None:
            current = dict(selected)
        else:
            current = self._default_model_dict(client, self.workspace_dir)
        self._current_model = current
        self.currentModelChanged.emit(dict(current) if current else None)
        return self._model_display(current)

    def _apply_selected_model_to_session(self) -> None:
        if self.client is None or not self.session_id or not self._selected_model:
            return
        try:
            self.client.set_session_model(
                self.session_id,
                str(self._selected_model.get("providerID") or ""),
                str(self._selected_model.get("id") or ""),
                str(self._selected_model.get("variant") or ""),
            )
        except OpenCodeError as exc:
            self._report_error(trf(f"应用已保存的模型失败，继续使用默认模型：{exc.message}"))

    def _handle_set_model(self, model: Any) -> None:
        if self.client is None or not self.session_id:
            self._report_error(trf("尚未连接 OpenCode，无法切换模型。"))
            self.currentModelChanged.emit(dict(self._current_model) if self._current_model else None)
            return
        if self.busy:
            self._report_error(trf("当前正在处理，请等待完成或点击停止后再切换模型。"))
            self.currentModelChanged.emit(dict(self._current_model) if self._current_model else None)
            return
        try:
            if not isinstance(model, dict) or not model.get("id") or not model.get("providerID"):
                default = self._default_model_dict(self.client, self.workspace_dir)
                if default is None:
                    self._report_error(trf("无法读取 OpenCode 默认模型，请稍后重试或选择一个具体模型。"))
                    self.currentModelChanged.emit(dict(self._current_model) if self._current_model else None)
                    return
                self.client.set_session_model(self.session_id, default["providerID"], default["id"], "")
                self._selected_model = None
                self._save_selected_model(None)
                self._current_model = default
            else:
                provider = str(model.get("providerID") or "")
                mid = str(model.get("id") or "")
                variant = str(model.get("variant") or "")
                match = next(
                    (m for m in self._models if m.get("providerID") == provider and m.get("id") == mid),
                    None,
                )
                if match is None:
                    self._report_error(trf("所选模型不在当前 OpenCode 可用模型列表中。"))
                    self.currentModelChanged.emit(dict(self._current_model) if self._current_model else None)
                    return
                if variant and variant not in (match.get("variants") or []):
                    variant = ""
                self.client.set_session_model(self.session_id, provider, mid, variant)
                selected = {
                    "providerID": provider,
                    "id": mid,
                    "name": str(match.get("name") or mid),
                    "variant": variant,
                }
                self._selected_model = selected
                self._save_selected_model(selected)
                self._current_model = selected
        except OpenCodeError as exc:
            self._report_error(trf(f"切换模型失败：{exc.message}"))
            self.currentModelChanged.emit(dict(self._current_model) if self._current_model else None)
            return
        self.currentModelChanged.emit(dict(self._current_model) if self._current_model else None)
        self._info["model"] = self._model_display(self._current_model)
        self.infoChanged.emit(dict(self._info))

    def _emit_sessions(self) -> None:
        if self.client is None:
            self.sessionsChanged.emit([])
            return
        try:
            items = self.client.list_sessions(self.workspace_dir, limit=30)
        except OpenCodeError:
            return
        sessions = []
        for item in items:
            if not isinstance(item, dict):
                continue
            t = item.get("time") if isinstance(item.get("time"), dict) else {}
            sessions.append(
                {
                    "id": str(item.get("id") or ""),
                    "title": str(item.get("title") or trf("新对话")),
                    "updated": t.get("updated") or t.get("created") or 0,
                    "current": str(item.get("id") or "") == self.session_id,
                }
            )
        self.sessionsChanged.emit(sessions)

    def _handle_new_session(self) -> None:
        if self.client is None:
            self._report_error(trf("尚未连接 OpenCode，无法新建对话。"))
            return
        if self.busy:
            self._report_error(trf("请先等待当前回复完成，或点击“停止”，再新建对话。"))
            return
        client = self.client
        try:
            session = client.create_session(self.workspace_dir, title=trf("PDF 编辑助手"))
        except OpenCodeError as exc:
            self._report_error(trf(f"新建对话失败：{exc.message}"))
            return
        self.session_id = str(session["id"])
        workspace.update_state(last_session_id=self.session_id)
        self._reset_turn_state()
        self._apply_selected_model_to_session()
        self._info.update(
            {
                "session_id": self.session_id,
                "title": str(session.get("title") or trf("新对话")),
                "model": self._model_display(self._current_model) or self._load_model_info(client),
            }
        )
        self.infoChanged.emit(dict(self._info))
        self._emit_sessions()
        self.messagesChanged.emit([])
        self.permissionsChanged.emit([])
        self.busyChanged.emit(False)
        self._refresh_mcp_status_async(client)

    def _handle_switch_session(self, session_id: str) -> None:
        if self.client is None:
            self._report_error(trf("尚未连接 OpenCode，无法切换对话。"))
            return
        if self.busy:
            self._report_error(trf("请先等待当前回复完成，或点击“停止”，再切换对话。"))
            return
        if not session_id or session_id == self.session_id:
            return
        self.session_id = session_id
        workspace.update_state(last_session_id=session_id)
        self._reset_turn_state()
        self._apply_selected_model_to_session()
        title = trf("新对话")
        try:
            for item in self.client.list_sessions(self.workspace_dir, limit=30):
                if item.get("id") == session_id:
                    title = str(item.get("title") or title)
                    break
        except OpenCodeError:
            pass
        self._info.update({"session_id": session_id, "title": title, "model": self._model_display(self._current_model)})
        self.infoChanged.emit(dict(self._info))
        self._emit_sessions()
        self.busyChanged.emit(False)
        self.liveTextCleared.emit()
        self.messagesChanged.emit(self._safe_get_messages())
        self.permissionsChanged.emit(self._safe_get_permissions())

    def _reset_turn_state(self) -> None:
        self.busy = False
        self._live.clear()
        self._refresh_due = False
        self._send_started_ms = 0

    def _refresh_mcp_status_async(self, client: OpenCodeClient) -> None:
        try:
            items = client.list_mcp(self.workspace_dir)
        except OpenCodeError:
            return
        status = "unknown"
        for item in items:
            if isinstance(item, dict) and item.get("name") == SERVER_NAME:
                st = item.get("status")
                status = str(st.get("status") if isinstance(st, dict) else st or "unknown")
                break
        if status != self._info.get("mcp_status"):
            self._info["mcp_status"] = status
            self.infoChanged.emit(dict(self._info))

    # ------------------------------------------------------------------
    # Send message / Stop / Permissions
    # ------------------------------------------------------------------
    def _handle_send(self, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        if self.client is None or not self.session_id:
            self._report_error(trf("尚未连接 OpenCode，请先等待连接成功或点击重试。"))
            return
        if self.busy:
            self._report_error(trf("上一条消息还在处理中，请等待完成或点击“停止”。"))
            return
        try:
            self.client.send_prompt(self.session_id, text)
        except OpenCodeUnavailable as exc:
            self._report_error(exc.message)
            # The service may restart: trigger reconnection
            self._handle_connect_failure(exc.message, "unavailable")
            return
        except OpenCodeError as exc:
            self._report_error(trf(f"发送消息失败：{exc.message}"))
            return
        self.busy = True
        self._send_started_ms = int(time.time() * 1000)
        self._live.clear()
        self._refresh_due = False
        self._last_refresh = 0.0
        self.busyChanged.emit(True)
        self.liveTextCleared.emit()
        self._refresh_snapshot(force_permissions=True)
        # Refresh the session list immediately (the first message may auto-generate a title)
        self._emit_sessions()

    def _handle_interrupt(self) -> None:
        if self.client is None or not self.session_id:
            return
        try:
            self.client.interrupt(self.session_id)
        except OpenCodeError as exc:
            self._report_error(trf(f"停止失败：{exc.message}"))
            return
        self._refresh_due = True

    def _handle_permission_reply(self, request_id: str, decision: str) -> None:
        if self.client is None or not self.session_id:
            return
        if decision not in ("once", "always", "reject"):
            self._report_error(trf("无效的权限回复。"))
            return
        try:
            self.client.reply_permission(self.session_id, request_id, decision)
        except OpenCodeError as exc:
            self._report_error(trf(f"回复权限请求失败：{exc.message}"))
            return
        self.permissionsChanged.emit(self._safe_get_permissions())
        self._refresh_due = True

    # ------------------------------------------------------------------
    # SSE events / periodic refresh
    # ------------------------------------------------------------------
    def _handle_sse_state(self, connected: bool, message: str) -> None:
        was = self._sse_connected
        self._sse_connected = connected
        if connected and not was:
            # Fetch a snapshot after reconnecting (the event stream does not replay history)
            self._refresh_due = True
        elif not connected and was:
            # Does not interrupt the UI; polling still serves as a fallback. Only polls faster while busy
            if self.busy:
                self._refresh_due = True

    def _event_session_id(self, event: dict[str, Any]) -> Optional[str]:
        data = event.get("data")
        if isinstance(data, dict):
            sid = data.get("sessionID")
            if isinstance(sid, str):
                return sid
            session = data.get("session")
            if isinstance(session, dict) and isinstance(session.get("id"), str):
                return session["id"]
        return None

    def _handle_sse_event(self, event: dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        etype = str(event.get("type") or "")
        if etype == "server.connected":
            self._refresh_due = True
            return
        if not self.session_id:
            return
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        sid = self._event_session_id(event)
        # Permission events may lack sessionID; refresh directly by type
        if etype.startswith("permission."):
            if not sid or sid == self.session_id:
                self._refresh_due = True
                self._refresh_permissions_only()
            return
        if sid != self.session_id:
            return
        if etype == "session.text.started":
            mid = str(data.get("assistantMessageID") or "")
            if mid:
                ordinal = int(data.get("ordinal") or 0)
                self._live.setdefault(mid, {})[ordinal] = ""
                self._emit_live(mid)
            return
        if etype == "session.text.delta":
            mid = str(data.get("assistantMessageID") or "")
            if mid:
                ordinal = int(data.get("ordinal") or 0)
                parts = self._live.setdefault(mid, {})
                parts[ordinal] = parts.get(ordinal, "") + str(data.get("delta") or "")
                self._emit_live(mid)
            return
        if etype == "session.text.ended":
            mid = str(data.get("assistantMessageID") or "")
            if mid:
                ordinal = int(data.get("ordinal") or 0)
                parts = self._live.setdefault(mid, {})
                text = data.get("text")
                if isinstance(text, str) and text:
                    parts[ordinal] = text
                self._emit_live(mid)
            return
        if etype.startswith("session.reasoning."):
            # Reasoning is not shown directly, but indicates the model is active
            if self.busy and not any(self._live.get(mid) for mid in self._live):
                pass
            return
        if etype.startswith("session.tool.") or etype.startswith("session.step.") or etype.startswith("session.execution.") or etype in (
            "session.inbox.delivered",
            "session.inbox.enqueued",
            "session.message.content.updated",
            "session.idle",
        ):
            self._refresh_due = True
            if etype in ("session.execution.succeeded", "session.execution.failed", "session.execution.interrupted", "session.idle"):
                # Immediately fetch the latest messages and permissions
                self._refresh_snapshot(force_permissions=True)
            return

    def _emit_live(self, message_id: str) -> None:
        parts = self._live.get(message_id) or {}
        text = "\n\n".join(parts[k] for k in sorted(parts.keys()) if parts[k])
        self.liveTextUpdated.emit(message_id, text)

    def _periodic(self) -> None:
        if self.busy and self.client is not None and self.session_id:
            now = time.time()
            interval = 0.35 if not self._sse_connected else 0.9
            if self._refresh_due and (now - self._last_refresh) >= 0.2:
                self._refresh_snapshot(force_permissions=False)
            elif (now - self._last_refresh) >= interval:
                self._refresh_snapshot(force_permissions=False)
        elif self._refresh_due and self.client is not None and self.session_id and not self.busy:
            if (time.time() - self._last_refresh) >= 0.5:
                self._refresh_snapshot(force_permissions=True)

    def _refresh_permissions_only(self) -> None:
        if self.client is None or not self.session_id:
            return
        try:
            permissions = self._normalize_permissions(self.client.get_permissions(self.session_id))
            self.permissionsChanged.emit(permissions)
        except OpenCodeError:
            pass

    def _safe_get_messages(self) -> list[dict[str, Any]]:
        if self.client is None or not self.session_id:
            return []
        try:
            return self.client.get_messages(self.session_id)
        except OpenCodeError as exc:
            self._report_error(trf(f"读取聊天记录失败：{exc.message}"), throttle=True)
            return []

    def _safe_get_permissions(self) -> list[dict[str, Any]]:
        if self.client is None or not self.session_id:
            return []
        try:
            return self._normalize_permissions(self.client.get_permissions(self.session_id))
        except OpenCodeError as exc:
            self._report_error(trf(f"读取权限请求失败：{exc.message}"), throttle=True)
            return []

    @staticmethod
    def _normalize_permissions(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for item in items or []:
            if not isinstance(item, dict):
                continue
            rid = item.get("id")
            if not rid:
                continue
            resources = item.get("resources")
            if isinstance(resources, list):
                res_text = ", ".join(str(x) for x in resources[:6])
            else:
                res_text = str(resources or "")
            out.append(
                {
                    "id": str(rid),
                    "action": str(item.get("action") or trf("操作")),
                    "resources": res_text,
                    "message": str(item.get("message") or ""),
                }
            )
        return out

    def _refresh_snapshot(self, force_permissions: bool = False) -> None:
        if self.client is None or not self.session_id:
            return
        self._refresh_due = False
        self._last_refresh = time.time()
        messages = None
        try:
            messages = self.client.get_messages(self.session_id)
        except OpenCodeUnavailable as exc:
            self._report_error(exc.message, throttle=True)
        except OpenCodeError as exc:
            self._report_error(trf(f"读取消息失败：{exc.message}"), throttle=True)
        if messages is not None:
            self.messagesChanged.emit(messages)
            if self.busy and self._turn_finished(messages):
                self._finish_turn(messages)
        if force_permissions or not self.busy:
            try:
                self.permissionsChanged.emit(self._normalize_permissions(self.client.get_permissions(self.session_id)))
            except OpenCodeError:
                pass
        elif self.busy:
            # Occasionally refresh the permission count even when busy, to avoid missing permission events without sessionID
            try:
                perms = self._normalize_permissions(self.client.get_permissions(self.session_id))
                self.permissionsChanged.emit(perms)
            except OpenCodeError:
                pass

    def _turn_finished(self, messages: list[dict[str, Any]]) -> bool:
        if not messages:
            return False
        top = messages[0]
        if not isinstance(top, dict) or top.get("type") != "idle":
            return False
        created = 0
        t = top.get("time")
        if isinstance(t, dict):
            try:
                created = int(t.get("created") or 0)
            except Exception:
                created = 0
        return created >= self._send_started_ms - 1500

    def _finish_turn(self, messages: Optional[list[dict[str, Any]]] = None) -> None:
        if messages:
            top = messages[0] if isinstance(messages[0], dict) else {}
            outcome = str(top.get("outcome") or "")
            if outcome in ("failed", "error"):
                self._report_error(trf("本轮处理未成功。请检查 OpenCode 的模型/Provider 配置、登录状态或网络后重试。"))
        self.busy = False
        self._live.clear()
        self._refresh_due = False
        self.busyChanged.emit(False)
        self.liveTextCleared.emit()
        # Final snapshot (including permission cleanup) and session title refresh
        try:
            if self.client is not None and self.session_id:
                self.messagesChanged.emit(self.client.get_messages(self.session_id))
                self.permissionsChanged.emit(self._normalize_permissions(self.client.get_permissions(self.session_id)))
        except OpenCodeError:
            pass
        self._emit_sessions()

    # ------------------------------------------------------------------
    # Error message
    # ------------------------------------------------------------------
    def _report_error(self, message: str, throttle: bool = False) -> None:
        now = time.time()
        if throttle and message == self._last_error and (now - self._last_error_time) < 4.0:
            return
        self._last_error = message
        self._last_error_time = now
        self.errorOccurred.emit(message)
