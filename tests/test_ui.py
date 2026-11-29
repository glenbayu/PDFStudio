"""Launch the actual egui frontend and capture its read-only smoke screenshot.

This is a native desktop smoke, not mouse/keyboard interaction coverage.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf as fitz
from sample.make_demo import build


def main():
    frontend = Path(os.environ.get(
        "PDFSTUDIO_FRONTEND", str(ROOT / "native" / "target" / "debug" / "PDFStudio.exe"))).resolve()
    assert frontend.is_file(), f"Build the native frontend first or set PDFSTUDIO_FRONTEND: {frontend}"
    with tempfile.TemporaryDirectory(prefix="pdfstudio_native_ui_") as directory:
        tmp = Path(directory)
        pdf = tmp / "demo.pdf"
        build(str(pdf))
        original = hashlib.sha256(pdf.read_bytes()).digest()
        screenshot = tmp / "frontend.png"
        env = os.environ.copy()
        env.update({
            "PDFSTUDIO_ROOT": str(ROOT),
            "PDFSTUDIO_PYTHON": sys.executable,
            "PDFSTUDIO_DATA_DIR": str(tmp / "settings"),
            "PDFSTUDIO_RECOVERY_DIR": str(tmp / "recovery"),
            "PDFSTUDIO_SIGNATURES_DIR": str(tmp / "signatures"),
            "PDFSTUDIO_SMOKE": str(screenshot),
            "PDFSTUDIO_MULTI_INSTANCE": "1",
            "QT_QPA_PLATFORM": "offscreen",
        })
        result = subprocess.run(
            [str(frontend), str(pdf)], cwd=tmp, env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        assert screenshot.is_file(), f"No native screenshot: {result.stdout}\n{result.stderr}"
        assert screenshot.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        image = fitz.Pixmap(str(screenshot))
        assert image.width >= 800 and image.height >= 500, (image.width, image.height)
        assert len(set(image.samples)) > 32, "Native screenshot is blank or has no rendered content"
        assert hashlib.sha256(pdf.read_bytes()).digest() == original, "Read-only smoke changed the PDF"
        print(f"[ok] native egui window screenshot: {image.width}x{image.height}; source PDF unchanged")


if __name__ == "__main__":
    main()
