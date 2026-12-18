# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build configuration: produces a single-file Windows executable."""

import os
import sys

from PyInstaller.utils.hooks import collect_all

datas = [("assets", "assets")]
binaries = []
hiddenimports = []

# Conda environment Python standard extensions (pyexpat, ctypes, etc.) depend on DLLs under Library/bin.
# PyInstaller default search paths do not find them, so bundle them explicitly to keep the single-file exe self-contained.
_conda_bin = os.path.join(sys.prefix, "Library", "bin")
for _dll in ("libexpat.dll", "liblzma.dll", "libbz2.dll", "ffi.dll"):
    _path = os.path.join(_conda_bin, _dll)
    if os.path.exists(_path):
        binaries.append((_path, "."))

# RapidOCR models and configuration files (ONNX models, config.yaml, etc.)
rapid_datas, rapid_binaries, rapid_hidden = collect_all("rapidocr_onnxruntime")
datas += rapid_datas
binaries += rapid_binaries
hiddenimports += rapid_hidden

# PyMuPDF (MuPDF runtime library)
pdf_datas, pdf_binaries, pdf_hidden = collect_all("pymupdf")
datas += pdf_datas
binaries += pdf_binaries
hiddenimports += pdf_hidden

hiddenimports += [
    "rapidocr_onnxruntime",
    "onnxruntime",
    "cv2",
    "PIL",
    "yaml",
    "pyclipper",
    "shapely",
    "pymupdf",
    "numpy",
    "coloredlogs",
    "humanfriendly",
]

excludes = [
    "tkinter",
    "matplotlib",
    "pandas",
    "scipy",
    "sympy",
    "mpmath",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "sphinx",
    "PyQt5",
    "PyQt6",
    "wx",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuick3D",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtPrintSupport",
    "PySide6.QtSql",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtUiTools",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtStateMachine",
    "PySide6.QtTextToSpeech",
    "PySide6.QtHttpServer",
    "PySide6.QtSpatialAudio",
    "PySide6.QtLocation",
    "PySide6.QtNetworkAuth",
    "PySide6.QtOpcUa",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PDFTextEditor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=["assets/app.ico"],
)
