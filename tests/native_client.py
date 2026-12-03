"""Small synchronous client for tests of the real private JSONL sidecar."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]


class RpcError(AssertionError):
    def __init__(self, error):
        self.code = error["code"]
        super().__init__(f"{self.code}: {error['message']}")


class NativeClient:
    def __init__(self, directory, *, backend_executable=None):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        for key, folder in (("PDFSTUDIO_RECOVERY_DIR", "recovery"),
                            ("PDFSTUDIO_SIGNATURES_DIR", "signatures"),
                            ("PDFSTUDIO_DATA_DIR", "settings")):
            env[key] = str(self.directory / folder)
        env["QT_QPA_PLATFORM"] = "offscreen"
        env["PYTHONIOENCODING"] = "utf-8"
        self.log_path = self.directory / "backend.stderr.log"
        self.log = self.log_path.open("w", encoding="utf-8")
        command = ([str(backend_executable)] if backend_executable else
                   [sys.executable, "-u", str(ROOT / "backend.py")])
        try:
            self.process = subprocess.Popen(
                command,
                cwd=self.directory, env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=self.log,
                text=True, encoding="utf-8", bufsize=1)
        except BaseException:
            self.log.close()
            raise
        self.responses = queue.Queue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        self.next_id = 1

    def _read(self):
        try:
            for line in self.process.stdout:
                self.responses.put(line)
        finally:
            self.responses.put(None)

    def exchange(self, line):
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        try:
            response = self.responses.get(timeout=60)
        except queue.Empty:
            raise AssertionError(f"Backend response timed out; {self.log_path.read_text(encoding='utf-8')}") from None
        assert response is not None, self.log_path.read_text(encoding="utf-8")
        value = json.loads(response)
        assert isinstance(value, dict) and "id" in value, value
        assert ("result" in value) != ("error" in value), value
        return value

    def request(self, method, **params):
        ident = self.next_id
        self.next_id += 1
        response = self.exchange(json.dumps({"id": ident, "method": method, "params": params}, allow_nan=False))
        assert response["id"] == ident, response
        if "error" in response:
            raise RpcError(response["error"])
        return response["result"]

    def execute(self, doc, operation, *, expected_revision=None, **args):
        return self.request("execute", doc=doc, operation=operation, args=args,
                            expected_revision=expected_revision)

    def reject(self, method, code, **params):
        try:
            self.request(method, **params)
        except RpcError as exc:
            assert exc.code == code, exc
        else:
            raise AssertionError(f"{method} unexpectedly succeeded: {params}")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            if self.process.poll() is None and exc_type is None:
                assert self.request("shutdown") == {"ok": True}
            self.process.stdin.close()
            try:
                status = self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=10)
                if exc_type is None:
                    raise AssertionError("Backend did not exit after shutdown") from None
            else:
                if exc_type is None:
                    assert status == 0, self.log_path.read_text(encoding="utf-8")
        finally:
            if self.process.poll() is None:
                self.process.kill()
                self.process.wait(timeout=10)
            self.reader.join(timeout=2)
            self.process.stdout.close()
            self.log.close()
