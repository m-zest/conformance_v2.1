"""GPU power sampler for Conformance's measured energy figures.

Reads the board power of every NVIDIA GPU on the host through NVML ten times a second, keeps the last
15 minutes in memory, and serves them over HTTP:

    GET /healthz                       {"ok": true, "devices": [...]} or 503 with the reason
    GET /samples?start=<unix>&end=<unix>   {"device": "...", "samples": [[unix_time, watts], ...]}

Watts are the sum over all GPUs. There is no simulated mode: without a GPU and the NVIDIA driver the
service reports why on /healthz and serves no samples, so the gateway keeps its estimates.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

log = logging.getLogger("power-sampler")
INTERVAL = float(os.getenv("SAMPLE_INTERVAL_SECONDS", "0.1"))
KEEP_SECONDS = float(os.getenv("KEEP_SECONDS", "900"))
PORT = int(os.getenv("PORT", "9100"))
MAX_WINDOW_SECONDS = 3600


class Sampler:
    def __init__(self) -> None:
        self.samples: deque[tuple[float, float]] = deque(maxlen=int(KEEP_SECONDS / INTERVAL) + 10)
        self.lock = threading.Lock()
        self.devices: list[str] = []
        self.error: str | None = None
        self.handles: list = []

    def start(self) -> None:
        try:
            import pynvml

            pynvml.nvmlInit()
            count = pynvml.nvmlDeviceGetCount()
            self.handles = [pynvml.nvmlDeviceGetHandleByIndex(i) for i in range(count)]
            self.devices = [_name(pynvml.nvmlDeviceGetName(h)) for h in self.handles]
            if not self.handles:
                self.error = "NVML found no GPU"
        except Exception as exc:   # no driver, no GPU, or the library is missing
            self.error = f"NVML is not available: {exc}"
        if self.error:
            log.error(self.error)
            return
        log.info("sampling %s every %.2f s", ", ".join(self.devices), INTERVAL)
        threading.Thread(target=self._run, name="sampler", daemon=True).start()

    def _run(self) -> None:
        import pynvml

        while True:
            started = time.time()
            try:
                watts = sum(pynvml.nvmlDeviceGetPowerUsage(h) for h in self.handles) / 1000.0   # milliwatts
                with self.lock:
                    self.samples.append((started, watts))
            except Exception as exc:
                self.error = f"reading power failed: {exc}"
                log.warning(self.error)
            time.sleep(max(0.0, INTERVAL - (time.time() - started)))

    def window(self, start: float, end: float) -> list[tuple[float, float]]:
        with self.lock:
            return [s for s in self.samples if start <= s[0] <= end]


def _name(value) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


sampler = Sampler()


class Handler(BaseHTTPRequestHandler):
    server_version = "conformance-power-sampler"

    def log_message(self, format: str, *args) -> None:   # noqa: A002
        return

    def _send(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:   # noqa: N802
        url = urlparse(self.path)
        if url.path == "/healthz":
            if sampler.error:
                self._send(503, {"ok": False, "error": sampler.error})
            else:
                self._send(200, {"ok": True, "devices": sampler.devices, "interval_seconds": INTERVAL})
            return
        if url.path != "/samples":
            self._send(404, {"error": "not found"})
            return
        if sampler.error:
            self._send(503, {"error": sampler.error})
            return
        query = parse_qs(url.query)
        try:
            start, end = float(query["start"][0]), float(query["end"][0])
        except (KeyError, ValueError):
            self._send(400, {"error": "start and end (unix seconds) are required"})
            return
        if end < start or end - start > MAX_WINDOW_SECONDS:
            self._send(400, {"error": f"the window must be between 0 and {MAX_WINDOW_SECONDS} seconds"})
            return
        self._send(200, {"device": " + ".join(sampler.devices), "samples": sampler.window(start, end)})


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sampler.start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
