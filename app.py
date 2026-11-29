"""Launch PDF Studio's Rust frontend; document processing runs in backend.py."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys


def main() -> int:
    root = Path(__file__).resolve().parent
    override = os.environ.get("PDFSTUDIO_FRONTEND")
    candidates = ([Path(override)] if override else [
        root / "native" / "target" / "release" / "PDFStudio.exe",
        root / "native" / "target" / "debug" / "PDFStudio.exe",
    ])
    frontend = next((path for path in candidates if path.is_file()), None)
    if frontend is None:
        print("Frontend Rust belum dibuild. Jalankan:\n"
              "  powershell -ExecutionPolicy Bypass -File run-native.ps1\n"
              "atau build.ps1 untuk membuat paket aplikasi.", file=sys.stderr)
        return 1
    return subprocess.run([str(frontend), *sys.argv[1:]], cwd=root, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
