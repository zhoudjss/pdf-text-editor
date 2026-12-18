"""Packaged exe smoke test: startup, digital PDFs, scanned OCR, and AI assistant connecting to local OpenCode."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDIDATES = ["PDFTextEditor.exe"]
DATA_DIR = os.path.join(tempfile.gettempdir(), "pdf_editor_exe_smoke_data")


def find_exe() -> str:
    for name in CANDIDATES:
        p = os.path.join(ROOT, "dist", name)
        if os.path.exists(p):
            return p
    raise FileNotFoundError("Packaged exe not found under dist/")


def run_smoke(exe: str, args: list[str], timeout: int = 120, extra_flags: list[str] | None = None) -> tuple[int, str, float]:
    log = os.path.join(tempfile.gettempdir(), "pdf_editor_exe_smoke.log")
    if os.path.exists(log):
        os.remove(log)
    cmd = [exe, "--smoke-test", "--smoke-log", log, *(extra_flags or []), *args]
    env = os.environ.copy()
    env["PDF_EDITOR_DATA_DIR"] = DATA_DIR
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, timeout=timeout, cwd=os.path.dirname(exe), env=env)
    except subprocess.TimeoutExpired:
        text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
        return -999, text + "\n<TIMEOUT>", time.time() - t0
    elapsed = time.time() - t0
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
    return proc.returncode, text, elapsed


def main() -> None:
    exe = find_exe()
    print("exe:", exe, round(os.path.getsize(exe) / 1024 / 1024, 1), "MB")
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if os.path.isdir(DATA_DIR):
        shutil.rmtree(DATA_DIR, ignore_errors=True)

    if which in ("all", "empty"):
        code, log, dt = run_smoke(exe, [], 60)
        print(f"--- empty launch: code={code} time={dt:.1f}s\n{log.strip()}")
        assert code == 0 and "window-shown" in log and "exit: 0" in log

    if which in ("all", "electronic"):
        code, log, dt = run_smoke(exe, [os.path.join(ROOT, "samples", "electronic_zh.pdf")], 90)
        print(f"--- electronic: code={code} time={dt:.1f}s\n{log.strip()}")
        assert code == 0 and "pages=2" in log and "exit: 0" in log

    if which in ("all", "scan", "scan_short"):
        code, log, dt = run_smoke(exe, [os.path.join(ROOT, "samples", "scan_zh.pdf")], 150)
        print(f"--- scan: code={code} time={dt:.1f}s\n{log.strip()}")
        assert code == 0 and "page0_kind=scan" in log and "exit: 0" in log
        # Verify that the OCR models load properly and recognize text in the packaged exe
        closing_line = next((ln for ln in log.splitlines() if ln.startswith("closing:")), "")
        assert "ocr_loaded=True" in closing_line and "blocks=" in closing_line, closing_line
        assert int(closing_line.split("blocks=")[-1]) >= 8, closing_line

    if which in ("all", "chat"):
        # Open the AI assistant in the packaged exe: discover local OpenCode, authenticate, create/resume sessions, and connect built-in MCP tools
        code, log, dt = run_smoke(
            exe,
            [os.path.join(ROOT, "samples", "electronic_zh.pdf")],
            150,
            extra_flags=["--smoke-chat"],
        )
        print(f"--- chat: code={code} time={dt:.1f}s\n{log.strip()}")
        assert code == 0 and "exit: 0" in log
        chat_line = next((ln for ln in log.splitlines() if ln.startswith("closing-chat:")), "")
        assert "state=ready" in chat_line, chat_line
        assert "mcp=connected" in chat_line, chat_line
        assert "version=2." in chat_line, chat_line
        sess_part = chat_line.split("sessions=")[-1].strip()
        assert int(sess_part) >= 1, chat_line

    print("EXE SMOKE TESTS PASSED")


if __name__ == "__main__":
    main()
