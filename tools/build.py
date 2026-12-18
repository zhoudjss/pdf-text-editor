"""One-click packaging: generate icon -> PyInstaller single-file exe."""
from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    os.chdir(ROOT)
    subprocess.run([sys.executable, os.path.join("tools", "make_icon.py")], check=True)
    log_path = os.path.join(ROOT, "build_pyinstaller.log")
    print("Running PyInstaller; log:", log_path)
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        proc = subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "PDFTextEditor.spec"],
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    if proc.returncode != 0:
        print("PyInstaller failed; see log:", log_path)
        sys.exit(proc.returncode)
    out = os.path.join(ROOT, "dist", "PDFTextEditor.exe")
    if not os.path.exists(out):
        print("Build output not found:", out)
        sys.exit(1)
    size_mb = os.path.getsize(out) / 1024 / 1024
    print(f"Build complete: {out} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
