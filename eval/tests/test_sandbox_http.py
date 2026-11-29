"""The sandbox HTTP service and its client, on a local port."""

from __future__ import annotations

import json
import threading
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer

import pytest

from conformance_eval.sandbox import HttpSandbox, SandboxError
from conformance_eval.suites import RunSpec
from sandbox_server import server as sandbox_server
from sandbox_server.runner import RESULT_MARKER


@pytest.fixture
def url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), sandbox_server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def post(url: str, path: str, body: bytes, headers: dict[str, str] | None = None) -> tuple[int, dict[str, object]]:
    request = urllib.request.Request(
        url + path, data=body, headers={"content-type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


async def test_client_runs_and_scans(url: str) -> None:
    sandbox = HttpSandbox(url, parallel=2)
    await sandbox.start()
    assert sandbox.version == "1"
    code = f"import json\nprint('{RESULT_MARKER}' + json.dumps({{'passed': True, 'tests_total': 1}}))"
    result = await sandbox.run(RunSpec(code=code, files={"data.txt": "x"}, timeout=10))
    assert result["status"] == "ok" and result["result"]["tests_total"] == 1
    scan = await sandbox.bandit("import os\nos.system(input())\n")
    assert scan["findings"][0]["test_id"] == "B605"
    await sandbox.close()


async def test_client_errors() -> None:
    sandbox = HttpSandbox("http://127.0.0.1:9", parallel=1)
    with pytest.raises(SandboxError, match="not reachable"):
        await sandbox.start()
    await sandbox.close()


def test_server_validates_requests(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    assert post(url, "/run", b"not json")[0] == 400
    assert post(url, "/run", json.dumps({"code": ""}).encode())[0] == 400
    assert post(url, "/run", json.dumps({"code": "x=1", "files": {"../x": "y"}}).encode())[0] == 400
    assert post(url, "/run", json.dumps({"code": "x=1", "timeout": 5000}).encode())[0] == 400
    assert post(url, "/run", json.dumps({"code": "x=1", "memory_mb": 1}).encode())[0] == 400
    assert post(url, "/bandit", json.dumps({"code": 5}).encode())[0] == 400
    assert post(url, "/other", b"{}")[0] == 404
    status, body = post(url, "/run", json.dumps({"code": "print('no verdict')", "timeout": 5}).encode())
    assert status == 200 and body["status"] == "error" and "no verdict" in str(body["stdout"])
    with urllib.request.urlopen(url + "/healthz", timeout=5) as resp:
        assert json.loads(resp.read())["ok"] is True
    monkeypatch.setattr(sandbox_server, "TOKEN", "t0ken")
    assert post(url, "/run", json.dumps({"code": "x=1"}).encode())[0] == 401
    assert post(url, "/run", json.dumps({"code": "x=1", "timeout": 5}).encode(), {"x-sandbox-token": "t0ken"})[0] == 200
