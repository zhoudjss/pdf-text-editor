"""Discovery, authentication, HTTP API, and SSE event stream wrapper for the local OpenCode 2.x background service."""
from __future__ import annotations
from ..i18n import trf

import base64
import http.client
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable, Optional


class OpenCodeError(Exception):
    """Base class for OpenCode-related errors."""

    def __init__(self, message: str, code: str = "error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class OpenCodeUnavailable(OpenCodeError):
    """Cases requiring user action such as not installed, service not started, unable to connect, or not configured."""


class OpenCodeAPIError(OpenCodeError):
    def __init__(self, message: str, status: int = 0, code: str = "api_error") -> None:
        super().__init__(message, code)
        self.status = int(status or 0)


@dataclass
class OpenCodeEndpoint:
    cli_path: str
    base_url: str
    auth_header: str
    password: str
    version: str


def _no_window_flags() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _cli_cmd(cli: str, args: list[str]) -> list[str]:
    low = cli.lower()
    if low.endswith(".cmd") or low.endswith(".bat"):
        return ["cmd", "/c", cli, *args]
    return [cli, *args]


def run_cli(cli: str, args: list[str], timeout: float = 20.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        _cli_cmd(cli, args),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_no_window_flags(),
    )


def find_opencode_cli() -> str:
    env_override = os.environ.get("PDF_EDITOR_OPENCODE_CLI")
    if env_override:
        path = os.path.expanduser(env_override.strip().strip('"'))
        if os.path.isfile(path):
            return path
        raise OpenCodeUnavailable(trf(f"环境变量 PDF_EDITOR_OPENCODE_CLI 指向的文件不存在：{path}"))
    candidates: list[str] = []
    found = shutil.which("opencode")
    if found:
        candidates.append(found)
    home = os.path.expanduser("~")
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    candidates += [
        os.path.join(home, ".opencode", "bin", "opencode.exe"),
        os.path.join(home, ".opencode", "bin", "opencode"),
        os.path.join(home, ".bun", "bin", "opencode.exe"),
        os.path.join(local, "Programs", "opencode", "opencode.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Links", "opencode.exe"),
        os.path.join(program_files, "opencode", "opencode.exe"),
        os.path.join(roaming, "npm", "opencode.cmd"),
    ]
    seen = set()
    for path in candidates:
        if not path:
            continue
        key = os.path.normcase(os.path.abspath(path))
        if key in seen:
            continue
        seen.add(key)
        if os.path.isfile(path):
            return path
    raise OpenCodeUnavailable(
        trf("未找到 OpenCode CLI（opencode）。请先安装 OpenCode 2.x 并完成模型登录/配置，"
        "确保 opencode 在 PATH 中或位于默认安装目录。")
    )


def _candidate_service_files() -> list[str]:
    home = os.path.expanduser("~")
    out = []
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        out.append(os.path.join(xdg, "opencode", "service.json"))
    out.append(os.path.join(home, ".config", "opencode", "service.json"))
    appdata = os.environ.get("APPDATA")
    if appdata:
        out.append(os.path.join(appdata, "opencode", "service.json"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out.append(os.path.join(local, "opencode", "service.json"))
    return out


def get_service_password() -> str:
    env_pwd = os.environ.get("OPENCODE_SERVICE_PASSWORD")
    if env_pwd:
        return env_pwd
    for path in _candidate_service_files():
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            pwd = data.get("password") if isinstance(data, dict) else None
            if isinstance(pwd, str) and pwd:
                return pwd
        except Exception:
            continue
    raise OpenCodeUnavailable(
        trf("无法读取 OpenCode 本机服务的鉴权信息（service.json）。请先在终端确认 OpenCode 已初始化并可正常运行。")
    )


def extract_url(text: str) -> Optional[str]:
    urls = re.findall(r"https?://[^\s'\"<>]+", text or "")
    urls = [u.rstrip(".,;)]}") for u in urls]
    for url in urls:
        if "127.0.0.1" in url or "localhost" in url or "[::1]" in url:
            return url.rstrip("/")
    return urls[0].rstrip("/") if urls else None


def _extract_error_message(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace") if raw else ""
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            for key in ("message", "error", "detail"):
                val = data.get(key)
                if isinstance(val, str) and val:
                    return val
                if isinstance(val, dict):
                    inner = val.get("message") or val.get("error")
                    if isinstance(inner, str) and inner:
                        return inner
            return text[:400]
    except Exception:
        pass
    return text[:400]


class OpenCodeClient:
    """Minimal Python client for the OpenCode 2.x HTTP API."""

    def __init__(self, base_url: str, auth_header: str, version: str = "", cli_path: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.auth_header = auth_header
        self.version = version
        self.cli_path = cli_path

    # ---------- Low-level HTTP ----------
    def request(
        self,
        method: str,
        path: str,
        params: Optional[dict[str, Any]] = None,
        body: Any = None,
        timeout: float = 30.0,
    ) -> Any:
        url = self.base_url + path
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean)
        data = None
        headers = {"Authorization": self.auth_header, "Accept": "application/json"}
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
                raw = resp.read()
                if not raw:
                    return None
                ctype = resp.headers.get("Content-Type", "")
                if "json" in ctype.lower() or raw[:1] in (b"{", b"[", b'"'):
                    return json.loads(raw.decode("utf-8"))
                return raw.decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = b""
            try:
                raw = exc.read()
            except Exception:
                pass
            message = _extract_error_message(raw) or f"HTTP {exc.code}"
            if exc.code == 401:
                raise OpenCodeUnavailable(
                    trf("本机 OpenCode 服务鉴权失败。请确认 OpenCode 服务正常运行（可在终端运行 opencode service status 检查）。")
                ) from exc
            raise OpenCodeAPIError(message, status=exc.code) from exc
        except urllib.error.URLError as exc:
            raise OpenCodeUnavailable(trf(f"无法连接本机 OpenCode 服务：{getattr(exc, 'reason', exc)}")) from exc
        except (TimeoutError, ConnectionError, OSError) as exc:
            raise OpenCodeUnavailable(trf(f"连接本机 OpenCode 服务超时或中断：{exc}")) from exc

    # ---------- Common Interfaces ----------
    def info(self) -> dict[str, Any]:
        data = self.request("GET", "/api/info", timeout=8.0)
        return data if isinstance(data, dict) else {}

    def list_mcp(self, directory: str) -> list[dict[str, Any]]:
        data = self.request("GET", "/api/mcp", params={"location[directory]": directory}, timeout=15.0)
        items = data.get("data") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []

    def reload_locations(self) -> None:
        self.request("POST", "/api/location/reload", timeout=30.0)

    def default_model(self, directory: str) -> Optional[dict[str, Any]]:
        try:
            data = self.request("GET", "/api/model/default", params={"location[directory]": directory}, timeout=15.0)
        except OpenCodeError:
            return None
        model = data.get("data") if isinstance(data, dict) else None
        return model if isinstance(model, dict) else None

    def list_models(self, directory: str) -> list[dict[str, Any]]:
        """List chat models available in this workspace (deduplicated, sorted by provider/name)."""
        data = self.request("GET", "/api/model", params={"directory": directory}, timeout=25.0)
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return []
        seen: set[tuple[str, str]] = set()
        models: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            mtype = str(item.get("type") or "chat")
            if mtype and mtype != "chat":
                continue
            if item.get("enabled") is False or str(item.get("status") or "").lower() in ("disabled", "deprecated"):
                continue
            mid = str(item.get("id") or item.get("modelID") or "").strip()
            provider = str(item.get("providerID") or "").strip()
            if not mid or not provider:
                continue
            key = (provider, mid)
            if key in seen:
                continue
            seen.add(key)
            variants: list[str] = []
            raw_variants = item.get("variants")
            if isinstance(raw_variants, list):
                for v in raw_variants:
                    if isinstance(v, dict):
                        vid = str(v.get("id") or "").strip()
                        if vid and vid not in variants:
                            variants.append(vid)
                    elif isinstance(v, str) and v and v not in variants:
                        variants.append(v)
            models.append(
                {
                    "id": mid,
                    "providerID": provider,
                    "name": str(item.get("name") or mid),
                    "variants": variants,
                }
            )
        models.sort(key=lambda m: (str(m["providerID"]).lower(), str(m["name"]).lower(), str(m["id"]).lower()))
        return models

    def set_session_model(
        self,
        session_id: str,
        provider_id: str,
        model_id: str,
        variant: str = "",
    ) -> Any:
        """Switch the model used by the session; an empty variant means the model's default variant."""
        model: dict[str, Any] = {"id": str(model_id), "providerID": str(provider_id)}
        if variant:
            model["variant"] = str(variant)
        return self.request(
            "POST",
            f"/api/session/{session_id}/model",
            body={"model": model},
            timeout=20.0,
        )

    def list_sessions(self, directory: str, limit: int = 30) -> list[dict[str, Any]]:
        data = self.request(
            "GET",
            "/api/session",
            params={"limit": str(int(limit)), "order": "desc", "directory": directory},
            timeout=20.0,
        )
        items = data.get("data") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []

    def create_session(self, directory: str, title: str = trf("PDF 编辑助手")) -> dict[str, Any]:
        data = self.request(
            "POST",
            "/api/session",
            body={"title": title, "location": {"directory": directory}},
            timeout=30.0,
        )
        session = data.get("data") if isinstance(data, dict) else None
        if not isinstance(session, dict) or not session.get("id"):
            raise OpenCodeAPIError(trf("OpenCode 创建会话失败：返回数据不完整。"))
        return session

    def get_messages(self, session_id: str, limit: int = 80) -> list[dict[str, Any]]:
        try:
            data = self.request("GET", f"/api/session/{session_id}/message", params={"limit": str(int(limit))}, timeout=20.0)
        except OpenCodeAPIError as exc:
            if exc.status == 400:
                data = self.request("GET", f"/api/session/{session_id}/message", timeout=20.0)
            else:
                raise
        items = data.get("data") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []

    def get_permissions(self, session_id: str) -> list[dict[str, Any]]:
        data = self.request("GET", f"/api/session/{session_id}/permission", timeout=15.0)
        items = data.get("data") if isinstance(data, dict) else None
        return items if isinstance(items, list) else []

    def reply_permission(self, session_id: str, request_id: str, decision: str, message: Optional[str] = None) -> Any:
        body: dict[str, Any] = {"decision": decision}
        if message:
            body["message"] = message
        return self.request("POST", f"/api/session/{session_id}/permission/{request_id}/reply", body=body, timeout=20.0)

    def send_prompt(self, session_id: str, text: str) -> Any:
        return self.request("POST", f"/api/session/{session_id}/prompt", body={"text": text}, timeout=45.0)

    def interrupt(self, session_id: str) -> Any:
        return self.request("POST", f"/api/session/{session_id}/interrupt", params={"resume": "false"}, timeout=15.0)

    def delete_session(self, session_id: str) -> Any:
        return self.request("DELETE", f"/api/session/{session_id}", timeout=15.0)


def discover_opencode(start_service: bool = True) -> tuple[OpenCodeClient, OpenCodeEndpoint]:
    """Find the local OpenCode CLI and background service, read local credentials, and verify API availability."""
    cli = find_opencode_cli()
    url: Optional[str] = None
    last_output = ""
    try:
        proc = run_cli(cli, ["service", "status"], timeout=12.0)
        last_output = (proc.stdout or "").strip()
        url = extract_url(last_output)
    except subprocess.TimeoutExpired:
        last_output = trf("service status 超时")
    except OSError as exc:
        raise OpenCodeUnavailable(trf(f"无法执行 opencode：{exc}")) from exc

    if not url and start_service:
        try:
            proc = run_cli(cli, ["service", "start"], timeout=25.0)
            last_output = (proc.stdout or "").strip() or last_output
        except subprocess.TimeoutExpired:
            pass
        except OSError as exc:
            raise OpenCodeUnavailable(trf(f"无法启动 OpenCode 后台服务：{exc}")) from exc
        for _ in range(10):
            time.sleep(0.5)
            try:
                proc = run_cli(cli, ["service", "status"], timeout=10.0)
                last_output = (proc.stdout or "").strip()
                url = extract_url(last_output)
            except subprocess.TimeoutExpired:
                url = None
            if url:
                break
    if not url:
        raise OpenCodeUnavailable(
            trf("OpenCode 后台服务未运行，且自动启动未成功。请先在终端运行 opencode service status 检查 OpenCode 是否正常。")
        )

    password = get_service_password()
    auth = "Basic " + base64.b64encode(("opencode:" + password).encode("utf-8")).decode("ascii")
    client = OpenCodeClient(url, auth, cli_path=cli)
    try:
        info = client.info()
    except OpenCodeUnavailable as exc:
        raise OpenCodeUnavailable(trf(f"已找到 OpenCode（{url}），但{exc.message}")) from exc
    except OpenCodeAPIError as exc:
        raise OpenCodeUnavailable(trf(f"OpenCode 服务接口不可用：{exc.message}")) from exc
    version = str(info.get("version") or "")
    major = 0
    try:
        major = int(version.split(".")[0])
    except Exception:
        major = 0
    if major < 2:
        raise OpenCodeUnavailable(
            trf(f"内置 AI 助手需要 OpenCode 2.x，当前服务版本为 {version or '未知'}。请先在终端运行 opencode upgrade 升级。")
        )
    client.version = version
    endpoint = OpenCodeEndpoint(cli_path=cli, base_url=url, auth_header=auth, password=password, version=version)
    return client, endpoint


class OpenCodeEventStream:
    """Subscribe to /api/event (SSE) in a background thread and reconnect automatically on disconnect. All callbacks run on that background thread."""

    def __init__(
        self,
        base_url: str,
        auth_header: str,
        on_event: Callable[[dict[str, Any]], None],
        on_state: Callable[[bool, str], None],
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.auth_header = auth_header
        self.on_event = on_event
        self.on_state = on_state
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._conn: Optional[http.client.HTTPConnection] = None
        self._lock = threading.Lock()
        parsed = urllib.parse.urlparse(self.base_url)
        self._host = parsed.hostname or "127.0.0.1"
        self._port = parsed.port or (443 if parsed.scheme == "https" else 80)
        self._https = parsed.scheme == "https"

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="opencode-events", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            conn = self._conn
            self._conn = None
        if conn is not None:
            try:
                if conn.sock is not None:
                    conn.sock.close()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=1.5)
            except Exception:
                pass

    def _run(self) -> None:
        while not self._stop.is_set():
            conn = None
            try:
                if self._https:
                    conn = http.client.HTTPSConnection(self._host, self._port, timeout=60)
                else:
                    conn = http.client.HTTPConnection(self._host, self._port, timeout=60)
                with self._lock:
                    if self._stop.is_set():
                        return
                    self._conn = conn
                conn.request(
                    "GET",
                    "/api/event",
                    headers={
                        "Authorization": self.auth_header,
                        "Accept": "text/event-stream",
                        "Cache-Control": "no-cache",
                    },
                )
                resp = conn.getresponse()
                if resp.status != 200:
                    raise ConnectionError(trf(f"事件流返回 HTTP {resp.status}"))
                self.on_state(True, "")
                data_lines: list[str] = []
                while not self._stop.is_set():
                    raw = resp.fp.readline()
                    if not raw:
                        break
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                    elif line == "":
                        if data_lines:
                            payload = "\n".join(data_lines)
                            data_lines = []
                            try:
                                event = json.loads(payload)
                                if isinstance(event, str):
                                    event = json.loads(event)
                                if isinstance(event, dict):
                                    self.on_event(event)
                            except Exception:
                                pass
                    # Support streams without blank-line separators: parse JSON line by line
                    elif line.startswith("{") and not data_lines:
                        try:
                            event = json.loads(line)
                            if isinstance(event, dict):
                                self.on_event(event)
                        except Exception:
                            pass
                if not self._stop.is_set():
                    raise ConnectionError(trf("事件流已断开"))
            except Exception as exc:
                if not self._stop.is_set():
                    try:
                        self.on_state(False, str(exc))
                    except Exception:
                        pass
                    self._stop.wait(1.2)
            finally:
                with self._lock:
                    if self._conn is conn:
                        self._conn = None
                try:
                    if conn is not None:
                        conn.close()
                except Exception:
                    pass
