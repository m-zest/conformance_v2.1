"""HTTP front of the sandbox. Reachable only on the internal compose network.

  GET  /healthz        liveness
  POST /run            {code, files, stdin, timeout, memory_mb} -> run result
  POST /bandit         {code} -> Bandit findings

Set SANDBOX_TOKEN to require the header "x-sandbox-token" on every POST.
"""

from __future__ import annotations

import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import VERSION
from .bandit_scan import scan
from .runner import RunError, RunRequest, run

MAX_BODY_BYTES = 64 * 1024 * 1024
TOKEN = os.getenv("SANDBOX_TOKEN", "")
SLOTS = threading.BoundedSemaphore(int(os.getenv("SANDBOX_PARALLEL", str(os.cpu_count() or 2))))
WORK_ROOT = os.getenv("SANDBOX_WORK_ROOT") or None


class Handler(BaseHTTPRequestHandler):
    server_version = "conformance-sandbox"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        if os.getenv("SANDBOX_LOG") == "1":
            super().log_message(format, *args)

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send(200, {"ok": True, "version": VERSION})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:
        if TOKEN and not hmac.compare_digest(self.headers.get("x-sandbox-token", ""), TOKEN):
            self._send(401, {"error": "sandbox token required"})
            return
        length = int(self.headers.get("content-length") or 0)
        if length <= 0 or length > MAX_BODY_BYTES:
            self._send(413, {"error": "body missing or too large"})
            return
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            self._send(400, {"error": "body is not JSON"})
            return
        try:
            if self.path == "/run":
                request = RunRequest.parse(data)
                with SLOTS:
                    self._send(200, run(request, WORK_ROOT).to_dict())
            elif self.path == "/bandit":
                code = data.get("code") if isinstance(data, dict) else None
                if not isinstance(code, str):
                    raise RunError("code must be a string")
                with SLOTS:
                    self._send(200, scan(code))
            else:
                self._send(404, {"error": "not found"})
        except RunError as exc:
            self._send(400, {"error": str(exc)})


def main() -> None:
    port = int(os.getenv("SANDBOX_PORT", "8080"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
