"""User directory state and OpenCode-specific workspace configuration required for portable operation."""
from __future__ import annotations

import json
import os
import secrets
import tempfile
from typing import Any

DEFAULT_MCP_PORT = 38917
SERVER_NAME = "pdf_editor_live"
# Allows tests to point to a fresh config directory; normal runs use %LOCALAPPDATA%\PDFTextEditor
ENV_DATA_DIR = "PDF_EDITOR_DATA_DIR"

AGENTS_MD = "# PDF Text Editor AI Assistant\n\nYou are running in the built-in chat window of \"PDF Text Editor\", operating the editor's **currently open PDF** through local MCP service tools.\n\nUsage rules:\n\n- When the user asks to view or modify the current PDF, first call the document info / text block list tools to get the latest state; do not assume document content.\n- Read and modify content only through the PDF tools provided by this service; do not use shell, scripts, or file editing tools to rewrite this PDF file.\n- Edit tools act directly on the document state in the editor: changes are shown in real time on the canvas and enter the editor's undo stack.\n- Unless the user explicitly asks to save, do not call the save tool; saving defaults to saving as a new PDF and cannot overwrite the original file.\n- The user may manually modify the document during the chat. Before each operation, rely on the latest state returned by tools; if a conflict is returned, review again before operating.\n- When done, briefly explain in Chinese what you changed, the corresponding page numbers, and whether it has been saved.\n"


def data_dir() -> str:
    override = os.environ.get(ENV_DATA_DIR)
    if override:
        base = os.path.abspath(override)
    else:
        local = os.environ.get("LOCALAPPDATA")
        base = os.path.join(local, "PDFTextEditor") if local else os.path.join(os.path.expanduser("~"), ".local", "share", "PDFTextEditor")
    os.makedirs(base, exist_ok=True)
    return base


def workspace_dir() -> str:
    path = os.path.join(data_dir(), "opencode-workspace")
    os.makedirs(path, exist_ok=True)
    return path


def state_path() -> str:
    return os.path.join(data_dir(), "state.json")


def _atomic_write(path: str, text: str) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def load_state() -> dict[str, Any]:
    path = state_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def save_state(state: dict[str, Any]) -> None:
    try:
        _atomic_write(state_path(), json.dumps(state, ensure_ascii=False, indent=2))
    except Exception:
        pass


def ensure_state() -> dict[str, Any]:
    state = load_state()
    changed = False
    if not isinstance(state.get("mcp_port"), int) or not (1024 <= int(state["mcp_port"]) <= 65535):
        state["mcp_port"] = DEFAULT_MCP_PORT
        changed = True
    token = state.get("mcp_token")
    if not isinstance(token, str) or len(token) < 24:
        state["mcp_token"] = secrets.token_urlsafe(32)
        changed = True
    if changed:
        save_state(state)
    return state


def update_state(**kwargs: Any) -> dict[str, Any]:
    state = load_state()
    state.update(kwargs)
    save_state(state)
    return state


def build_opencode_config(port: int, token: str) -> dict[str, Any]:
    return {
        "$schema": "https://opencode.ai/config.json",
        "mcp": {
            "servers": {
                SERVER_NAME: {
                    "type": "remote",
                    "url": f"http://127.0.0.1:{int(port)}/mcp",
                    "oauth": False,
                    "headers": {"Authorization": f"Bearer {token}"},
                    "codemode": False,
                }
            }
        },
        "permissions": [
            {
                "action": f"{SERVER_NAME}_*",
                "resource": "*",
                "effect": "allow",
            }
        ],
    }


def ensure_opencode_workspace(port: int, token: str) -> tuple[str, bool]:
    """Write/update the dedicated OpenCode workspace configuration; returns (workspace path, whether config changed)."""
    directory = workspace_dir()
    config_path = os.path.join(directory, "opencode.json")
    config = build_opencode_config(port, token)
    text = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
    changed = False
    old = None
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            old = fh.read()
    except OSError:
        old = None
    if old != text:
        _atomic_write(config_path, text)
        changed = True
    agents_path = os.path.join(directory, "AGENTS.md")
    try:
        with open(agents_path, "r", encoding="utf-8") as fh:
            old_agents = fh.read()
    except OSError:
        old_agents = None
    if old_agents != AGENTS_MD:
        _atomic_write(agents_path, AGENTS_MD)
    return directory, changed
