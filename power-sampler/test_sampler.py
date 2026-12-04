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


class FakeData:
    def __init__(self, cpu, ram):
        self.cpu_energy, self.ram_energy = cpu, ram


class FakeTracker:
    """Stands in for CodeCarbon's OfflineEmissionsTracker."""

    def __init__(self, mode="cpu_load"):
        self._hardware = [types.SimpleNamespace(), _cpu(mode)]
        self._conf = {"cpu_model": "Test CPU", "ram_total_size": 64}

    def start(self):
        pass

    def start_task(self, name):
        pass

    def stop_task(self):
        return FakeData(0.000002, 0.000001)


def _cpu(mode):
    cls = type("CPU", (), {})
    obj = cls()
    obj._mode = mode
    return obj


def no_cpu_ram(module):
    module.meter = module.CpuRamMeter(tracker_factory=lambda: (_ for _ in ()).throw(RuntimeError("no CodeCarbon")))
    module.meter.start()


def test_sums_all_gpus_and_serves_a_window(fake_nvml):
    import sampler as module

    module.sampler = module.Sampler()
    module.sampler.start()
    no_cpu_ram(module)
    time.sleep(0.35)
    server, base = serve(module)
    status, health = get(f"{base}/healthz")
    assert status == 200 and health["gpu"]["devices"] == ["Test GPU", "Test GPU"]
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
    no_cpu_ram(module)
    server, base = serve(module)
    status, health = get(f"{base}/healthz")
    assert status == 503 and "Driver Not Loaded" in health["gpu"]["error"]
    assert get(f"{base}/samples?start=1&end=2")[0] == 503
    server.shutdown()


def no_gpu(module, monkeypatch):
    nvml = types.ModuleType("pynvml")

    def fail():
        raise RuntimeError("no GPU")

    nvml.nvmlInit = fail
    monkeypatch.setitem(sys.modules, "pynvml", nvml)
    module.sampler = module.Sampler()
    module.sampler.start()


@pytest.mark.parametrize(("mode", "method"), [("cpu_load", "estimated"), ("intel_rapl", "measured")])
def test_cpu_and_ram_windows_with_the_method_codecarbon_used(monkeypatch, mode, method):
    import sampler as module

    no_gpu(module, monkeypatch)
    monkeypatch.setattr(module, "CPU_RAM_INTERVAL", 0.05)
    module.meter = module.CpuRamMeter(tracker_factory=lambda: FakeTracker(mode))
    module.meter.start()
    time.sleep(0.3)
    server, base = serve(module)
    status, health = get(f"{base}/healthz")
    assert status == 200 and health["cpu_ram"]["cpu_method"] == method and health["cpu_ram"]["ram_method"] == "estimated"
    now = time.time()
    status, data = get(f"{base}/samples?start={now - 5}&end={now}")
    assert status == 200 and data["samples"] == [] and data["gpu_count"] == 0
    assert data["cpu_ram"] and all(w[2] == 0.000002 and w[3] == 0.000001 for w in data["cpu_ram"])
    assert data["cpu_method"] == method and "Test CPU" in data["cpu_detail"]
    if method == "estimated":
        assert "estimated by CodeCarbon" in data["cpu_detail"]
    server.shutdown()


def test_real_codecarbon_reads_this_machine(monkeypatch):
    """CodeCarbon itself, on the machine running the tests: CPU is labelled measured only with RAPL."""
    pytest.importorskip("codecarbon")
    import sampler as module

    no_gpu(module, monkeypatch)
    monkeypatch.setattr(module, "CPU_RAM_INTERVAL", 0.5)
    module.meter = module.CpuRamMeter()
    module.meter.start()
    assert module.meter.error is None
    time.sleep(1.4)
    windows = module.meter.window(0, time.time() + 1)
    assert windows and all(w[2] >= 0 and w[3] > 0 for w in windows)
    assert module.meter.cpu_method in ("measured", "estimated")
