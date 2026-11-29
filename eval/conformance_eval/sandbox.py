"""Clients for the test sandbox: over HTTP (the sandbox service) or in this process (tests only)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any, Protocol

import httpx

from .suites import RunSpec


class SandboxError(RuntimeError):
    pass


class Sandbox(Protocol):
    version: str

    async def run(self, spec: RunSpec) -> dict[str, Any]: ...

    async def bandit(self, code: str) -> dict[str, Any]: ...

    async def close(self) -> None: ...


class HttpSandbox:
    def __init__(self, url: str, token: str = "", parallel: int = 4) -> None:
        headers = {"x-sandbox-token": token} if token else {}
        self._client = httpx.AsyncClient(base_url=url, headers=headers, timeout=httpx.Timeout(960.0, connect=10.0))
        self._slots = asyncio.Semaphore(parallel)
        self.version = "unknown"

    async def start(self) -> None:
        try:
            resp = await self._client.get("/healthz")
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            raise SandboxError(f"the sandbox is not reachable: {exc}") from exc
        self.version = str(resp.json().get("version", "unknown"))

    async def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        async with self._slots:
            for attempt in range(3):
                try:
                    resp = await self._client.post(path, json=payload)
                except httpx.HTTPError as exc:
                    if attempt == 2:
                        raise SandboxError(f"sandbox call failed: {exc}") from exc
                    await asyncio.sleep(2**attempt)
                    continue
                if resp.status_code != 200:
                    raise SandboxError(f"sandbox returned HTTP {resp.status_code}: {resp.text[:300]}")
                data = resp.json()
                return data if isinstance(data, dict) else {}
        raise SandboxError("unreachable")  # pragma: no cover

    async def run(self, spec: RunSpec) -> dict[str, Any]:
        return await self._post("/run", spec.payload())

    async def bandit(self, code: str) -> dict[str, Any]:
        return await self._post("/bandit", {"code": code})

    async def close(self) -> None:
        await self._client.aclose()


class LocalSandbox:
    """Runs the sandbox runner in this process, for the evaluation's own tests. Not isolated."""

    def __init__(self, parallel: int = 4) -> None:
        root = Path(__file__).resolve().parents[2] / "sandbox"
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from sandbox_server import VERSION

        self.version = f"local-{VERSION}"
        self._slots = asyncio.Semaphore(parallel)

    async def run(self, spec: RunSpec) -> dict[str, Any]:
        from sandbox_server.runner import RunRequest, run

        request = RunRequest.parse(spec.payload())
        async with self._slots:
            result = await asyncio.to_thread(run, request)
        data: dict[str, Any] = result.to_dict()
        return data

    async def bandit(self, code: str) -> dict[str, Any]:
        from sandbox_server.bandit_scan import scan

        async with self._slots:
            found: dict[str, Any] = await asyncio.to_thread(scan, code)
        return found

    async def close(self) -> None:
        return None
