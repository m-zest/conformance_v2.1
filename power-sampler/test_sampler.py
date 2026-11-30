"""Tests for the power sampler, with a stand-in for NVML (no GPU is needed to run them)."""
import json
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest


@pytest.fixture
def fake_nvml(monkeypatch):
    nvml = types.ModuleType("pynvml")
    nvml.nvmlInit = lambda: None
    nvml.nvmlDeviceGetCount = lambda: 2
    nvml.nvmlDeviceGetHandleByIndex = lambda i: i
    nvml.nvmlDeviceGetName = lambda h: b"Test GPU"
    nvml.nvmlDeviceGetPowerUsage = lambda h: 150_000   # milliwatts
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    return nvml


def serve(module):
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=2) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_sums_all_gpus_and_serves_a_window(fake_nvml):
    import sampler as module

    module.sampler = module.Sampler()
    module.sampler.start()
    time.sleep(0.35)
    server, base = serve(module)
    status, health = get(f"{base}/healthz")
    assert status == 200 and health["devices"] == ["Test GPU", "Test GPU"]
    now = time.time()
    status, data = get(f"{base}/samples?start={now - 5}&end={now}")
    assert status == 200 and data["samples"] and all(w == 300.0 for _, w in data["samples"])
    assert get(f"{base}/samples?start={now}&end={now - 1}")[0] == 400
    assert get(f"{base}/samples")[0] == 400
    server.shutdown()


def test_reports_why_when_there_is_no_gpu(monkeypatch):
    nvml = types.ModuleType("pynvml")

    def fail():
        raise RuntimeError("Driver Not Loaded")

    nvml.nvmlInit = fail
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    import sampler as module

    module.sampler = module.Sampler()
    module.sampler.start()
    server, base = serve(module)
    status, health = get(f"{base}/healthz")
    assert status == 503 and "Driver Not Loaded" in health["error"]
    assert get(f"{base}/samples?start=1&end=2")[0] == 503
    server.shutdown()
