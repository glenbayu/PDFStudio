# -*- mode: python ; coding: utf-8 -*-
"""Python document-engine sidecar; PDFStudio.exe is built by Cargo."""
import os
from PyInstaller.utils.hooks import collect_submodules, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
hidden = (
    ["pymupdf", "fitz", "core.native_backend", "core.ocr", "core.transfer",
     "core.signatures", "core.exporter", "cryptography.hazmat.bindings._rust",
     "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtPrintSupport"]
    + collect_submodules("pyhanko")
    + collect_submodules("pyhanko_certvalidator")
    + collect_submodules("fontTools.ttLib")
)
a = Analysis(
    [os.path.join(ROOT, "backend.py")],
    pathex=[ROOT], binaries=[], datas=copy_metadata("fonttools"), hiddenimports=hidden,
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia",
              "numpy", "onnxruntime", "tkinter", "matplotlib", "IPython"],
    noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="PDFStudioBackend", debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False,
    # The Rust parent provides private stdin/stdout pipes and hides the console.
    console=True, disable_windowed_traceback=False,
    icon=os.path.join(ROOT, "assets", "app.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="PDFStudioBackend")
