"""Private JSONL sidecar for the native PDF Studio frontend (no Qt window)."""
from __future__ import annotations

import contextlib
import json
import sys

with contextlib.redirect_stdout(sys.stderr):
    from core.native_backend import NativeBackend, RpcError, json_value


def serve(input_stream=None, output_stream=None) -> None:
    source = input_stream or sys.stdin
    sink = output_stream or sys.stdout
    backend = NativeBackend()
    try:
        for line in source:
            request_id = None
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise RpcError("invalid_request", "Request must be an object")
                request_id = request.get("id")
                if type(request_id) is not int or not 0 <= request_id < 2**64:
                    raise RpcError("invalid_request", "id must be a nonnegative u64")
                if not isinstance(request.get("method"), str):
                    raise RpcError("invalid_request", "method must be a string")
                params = request.get("params", {})
                if not isinstance(params, dict):
                    raise RpcError("invalid_params", "params must be an object")
                # Third-party PDF/OCR/signing libraries must never write to the pipe.
                with contextlib.redirect_stdout(sys.stderr):
                    result = backend.dispatch(request["method"], params)
                response = {"id": request_id, "result": json_value(result)}
            except RpcError as exc:
                response = {"id": request_id, "error": {"code": exc.code, "message": str(exc)}}
            except (TypeError, ValueError, KeyError, IndexError) as exc:
                response = {"id": request_id, "error": {"code": "invalid_params", "message": str(exc)}}
            except Exception as exc:
                response = {"id": request_id, "error": {"code": "operation_failed", "message": str(exc)}}
            sink.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
            sink.flush()
            if backend.stopping:
                break
    finally:
        with contextlib.redirect_stdout(sys.stderr):
            backend.cleanup()


if __name__ == "__main__":
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    serve()
