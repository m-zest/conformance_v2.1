"""Energy reader for Conformance's measured energy figures: GPU through NVML, CPU and RAM through CodeCarbon.

Runs on a machine whose energy Conformance attributes: a server that runs local models (per-request
figures) or the Conformance host itself (the platform's own footprint). Keeps the last 15 minutes in
memory and serves them over HTTP:

    GET /healthz        {"ok": true, "gpu": {...}, "cpu_ram": {...}} or 503 when nothing can be read
    GET /samples?start=<unix>&end=<unix>
        {"device": "...", "gpu_count": n, "samples": [[unix_time, watts], ...],
         "cpu_ram": [[start, end, cpu_kwh, ram_kwh], ...],
         "cpu_method": "measured" | "estimated", "cpu_detail": "...",
         "ram_method": "estimated", "ram_detail": "..."}

GPU: board power of every NVIDIA GPU, summed, ten times a second (NVML). CPU and RAM: CodeCarbon
(pinned in requirements.txt) in machine mode, one window per second. CodeCarbon reads real CPU power
from Intel RAPL counters when the machine exposes them (bare metal, readable /sys/class/powercap);
otherwise it estimates CPU power from the CPU load and the processor's rated power (TDP), and the
reading is labelled "estimated", never "measured". RAM power is always CodeCarbon's estimate from the
installed memory. There is no simulated mode: what cannot be read is reported on /healthz.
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
CPU_RAM_INTERVAL = float(os.getenv("CPU_RAM_INTERVAL_SECONDS", "1.0"))
KEEP_SECONDS = float(os.getenv("KEEP_SECONDS", "900"))
PORT = int(os.getenv("PORT", "9100"))
CPU_RAM = os.getenv("CPU_RAM", "on").lower() not in ("0", "off", "false", "no")
MAX_WINDOW_SECONDS = 3600
# CodeCarbon CPU modes that read the hardware's own energy counters.
MEASURED_CPU_MODES = {"intel_rapl": "Intel RAPL counters", "windows_emi": "Windows energy meter",
                      "intel_power_gadget": "Intel Power Gadget", "apple_powermetrics": "Apple powermetrics"}


class Sampler:
    """GPU board power through NVML."""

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
            log.warning("GPU: %s", self.error)
            return
        log.info("sampling %s every %.2f s", ", ".join(self.devices), INTERVAL)
        threading.Thread(target=self._run, name="gpu-sampler", daemon=True).start()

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


class CpuRamMeter:
    """CPU and RAM energy per window through CodeCarbon's task API, with the method CodeCarbon used."""

    def __init__(self, tracker_factory=None) -> None:
        self.windows: deque[tuple[float, float, float, float]] = deque(maxlen=int(KEEP_SECONDS / CPU_RAM_INTERVAL) + 10)
        self.lock = threading.Lock()
        self.error: str | None = None
        self.cpu_method = "estimated"
        self.cpu_detail = ""
        self.ram_detail = ""
        self.version = ""
        self.tracker_factory = tracker_factory or _codecarbon_tracker

    def start(self) -> None:
        if not CPU_RAM:
            self.error = "CPU and RAM reading is switched off (CPU_RAM=off)"
            return
        try:
            self.tracker = self.tracker_factory()
            self.tracker.start()
            self._describe()
        except Exception as exc:
            self.error = f"CodeCarbon could not start: {exc}"
            log.warning("CPU/RAM: %s", self.error)
            return
        log.info("CPU: %s; RAM: %s", self.cpu_detail, self.ram_detail)
        threading.Thread(target=self._run, name="cpu-ram-meter", daemon=True).start()

    def _describe(self) -> None:
        try:
            from codecarbon import __version__ as version
        except Exception:
            version = "unknown"
        self.version = str(version)
        cpu = next((h for h in getattr(self.tracker, "_hardware", []) if type(h).__name__ in ("CPU", "AppleSiliconChip")),
                   None)
        mode = getattr(cpu, "_mode", None) or "unknown"
        model = getattr(self.tracker, "_conf", {}).get("cpu_model") or "CPU"
        if mode in MEASURED_CPU_MODES:
            self.cpu_method = "measured"
            self.cpu_detail = f"{model}: read from {MEASURED_CPU_MODES[mode]} by CodeCarbon {self.version}"
        else:
            self.cpu_method = "estimated"
            how = "CPU load x rated power (TDP)" if mode == "cpu_load" else "rated power (TDP)"
            self.cpu_detail = (f"{model}: estimated by CodeCarbon {self.version} from {how}; the machine does not "
                               "expose readable energy counters")
        size = getattr(self.tracker, "_conf", {}).get("ram_total_size")
        self.ram_detail = (f"estimated by CodeCarbon {self.version} from the installed memory"
                           + (f" ({float(size):.0f} GB)" if size else ""))

    def _run(self) -> None:
        while True:
            started = time.time()
            try:
                self.tracker.start_task("window")
                time.sleep(CPU_RAM_INTERVAL)
                data = self.tracker.stop_task()
                ended = time.time()
                with self.lock:
                    self.windows.append((started, ended, float(data.cpu_energy or 0.0), float(data.ram_energy or 0.0)))
            except Exception as exc:
                self.error = f"reading CPU and RAM failed: {exc}"
                log.warning(self.error)
                time.sleep(CPU_RAM_INTERVAL)

    def window(self, start: float, end: float) -> list[tuple[float, float, float, float]]:
        with self.lock:
            return [w for w in self.windows if w[1] >= start and w[0] <= end]


def _codecarbon_tracker():
    from codecarbon import OfflineEmissionsTracker

    # Only energy is used: Conformance applies its own grid factors. The country is required by the offline
    # tracker and does not affect energy.
    return OfflineEmissionsTracker(country_iso_code=os.getenv("CODECARBON_COUNTRY", "DEU"),
                                   measure_power_secs=CPU_RAM_INTERVAL, save_to_file=False, log_level="error",
                                   tracking_mode="machine", allow_multiple_runs=True)


def _name(value) -> str:
    return value.decode() if isinstance(value, bytes) else str(value)


sampler = Sampler()
meter = CpuRamMeter()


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

    def _status(self) -> dict:
        return {
            "gpu": {"ok": sampler.error is None, "devices": sampler.devices, "error": sampler.error,
                    "interval_seconds": INTERVAL},
            "cpu_ram": {"ok": meter.error is None, "error": meter.error, "cpu_method": meter.cpu_method,
                        "cpu_detail": meter.cpu_detail, "ram_method": "estimated", "ram_detail": meter.ram_detail,
                        "codecarbon": meter.version, "interval_seconds": CPU_RAM_INTERVAL},
        }

    def do_GET(self) -> None:   # noqa: N802
        url = urlparse(self.path)
        status = self._status()
        anything = status["gpu"]["ok"] or status["cpu_ram"]["ok"]
        if url.path == "/healthz":
            self._send(200 if anything else 503, {"ok": anything, **status})
            return
        if url.path != "/samples":
            self._send(404, {"error": "not found"})
            return
        if not anything:
            self._send(503, {"error": "; ".join(e for e in (sampler.error, meter.error) if e)})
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
        gpu_ok, cpu_ok = status["gpu"]["ok"], status["cpu_ram"]["ok"]
        self._send(200, {
            "device": " + ".join(sampler.devices) if gpu_ok else "",
            "gpu_count": len(sampler.devices) if gpu_ok else 0,
            "samples": sampler.window(start, end) if gpu_ok else [],
            "cpu_ram": meter.window(start, end) if cpu_ok else [],
            "cpu_method": meter.cpu_method if cpu_ok else None,
            "cpu_detail": meter.cpu_detail if cpu_ok else None,
            "ram_method": "estimated" if cpu_ok else None,
            "ram_detail": meter.ram_detail if cpu_ok else None,
        })


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sampler.start()
    meter.start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
