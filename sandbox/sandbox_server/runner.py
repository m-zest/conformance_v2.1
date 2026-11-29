"""Run one Python script in a child process with resource limits.

Isolation comes in two layers. The container (docker-compose.routing.yml) has no network,
a read-only root file system, no capabilities and a non-root user. Inside it, every run gets
its own temporary directory, a minimal environment, CPU time, memory, process and file size
limits, a wall-clock timeout that kills the whole process group, and capped output.

The harness inside the script reports its verdict on a line that starts with RESULT_MARKER.
This protects against accidents and misbehaving code, not against code written to forge a
verdict; every verdict can be re-checked from the cached model answers.
"""

from __future__ import annotations

import contextlib
import json
import os
import resource
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import IO, Any

RESULT_MARKER = "@@CONFORMANCE_RESULT@@"
MAX_OUTPUT_BYTES = 64 * 1024
MAX_FILES = 32
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TIMEOUT_SECONDS = 900.0
MAX_MEMORY_MB = 8192


class RunError(ValueError):
    """The run request is not valid."""


@dataclass
class RunRequest:
    code: str
    files: Mapping[str, str] = field(default_factory=dict)
    stdin: str = ""
    timeout: float = 30.0
    memory_mb: int = 2048

    @classmethod
    def parse(cls, data: Any) -> RunRequest:
        if not isinstance(data, Mapping):
            raise RunError("the request must be a JSON object")
        code = data.get("code")
        if not isinstance(code, str) or not code.strip():
            raise RunError("code must be a non-empty string")
        files = data.get("files") or {}
        if not isinstance(files, Mapping) or len(files) > MAX_FILES:
            raise RunError(f"files must be an object with at most {MAX_FILES} entries")
        for name, content in files.items():
            if not isinstance(name, str) or not isinstance(content, str):
                raise RunError("file names and contents must be strings")
            if "/" in name or "\\" in name or name.startswith(".") or name in ("main.py", "") or len(name) > 100:
                raise RunError(f"file name not allowed: {name!r}")
            if len(content.encode()) > MAX_FILE_BYTES:
                raise RunError(f"file too large: {name}")
        stdin = data.get("stdin") or ""
        if not isinstance(stdin, str):
            raise RunError("stdin must be a string")
        timeout = data.get("timeout", 30.0)
        memory = data.get("memory_mb", 2048)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= MAX_TIMEOUT_SECONDS:
            raise RunError(f"timeout must be between 0 and {MAX_TIMEOUT_SECONDS:.0f} seconds")
        if isinstance(memory, bool) or not isinstance(memory, int) or not 64 <= memory <= MAX_MEMORY_MB:
            raise RunError(f"memory_mb must be between 64 and {MAX_MEMORY_MB}")
        return cls(code=code, files=dict(files), stdin=stdin, timeout=float(timeout), memory_mb=memory)


@dataclass
class RunResult:
    status: str  # ok | failed | timeout | error
    exit_code: int | None
    duration_ms: float
    stdout: str
    stderr: str
    result: dict[str, Any] | None
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _limits(memory_mb: int, cpu_seconds: int) -> Any:
    def apply() -> None:  # pragma: no cover - runs in the child process
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
        memory = memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE_BYTES, MAX_FILE_BYTES))
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))
        resource.setrlimit(resource.RLIMIT_NPROC, (512, 512))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return apply


def _environment(workdir: str) -> dict[str, str]:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": workdir,
        "TMPDIR": workdir,
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONIOENCODING": "utf-8",
        "MPLBACKEND": "Agg",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "NUMEXPR_NUM_THREADS": "1",
        "TF_CPP_MIN_LOG_LEVEL": "3",
    }


class _Capture(threading.Thread):
    """Reads a pipe to the end, keeping at most MAX_OUTPUT_BYTES."""

    def __init__(self, pipe: IO[bytes]) -> None:
        super().__init__(daemon=True)
        self.pipe = pipe
        self.chunks: list[bytes] = []
        self.size = 0
        self.truncated = False

    def run(self) -> None:
        while True:
            chunk = self.pipe.read(65536)
            if not chunk:
                break
            if self.size < MAX_OUTPUT_BYTES:
                keep = chunk[: MAX_OUTPUT_BYTES - self.size]
                self.chunks.append(keep)
                self.size += len(keep)
            if len(chunk) and self.size >= MAX_OUTPUT_BYTES:
                self.truncated = True

    @property
    def text(self) -> str:
        return b"".join(self.chunks).decode("utf-8", "replace")


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)


def extract_result(stdout: str) -> tuple[str, dict[str, Any] | None]:
    """Split the harness verdict line from the program output."""
    result: dict[str, Any] | None = None
    kept: list[str] = []
    for line in stdout.splitlines():
        if line.startswith(RESULT_MARKER):
            try:
                parsed = json.loads(line[len(RESULT_MARKER) :])
                result = parsed if isinstance(parsed, dict) else None
            except ValueError:
                result = None
        else:
            kept.append(line)
    return "\n".join(kept), result


def run(request: RunRequest, work_root: str | None = None) -> RunResult:
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="run-", dir=work_root) as workdir:
        for name, content in request.files.items():
            Path(workdir, name).write_text(content, encoding="utf-8")
        Path(workdir, "main.py").write_text(request.code, encoding="utf-8")
        cpu = int(request.timeout) + 2
        proc = subprocess.Popen(
            [sys.executable, "-s", "-B", "main.py"],
            cwd=workdir,
            env=_environment(workdir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=_limits(request.memory_mb, cpu),
            start_new_session=True,
            close_fds=True,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        out, err = _Capture(proc.stdout), _Capture(proc.stderr)
        out.start()
        err.start()
        try:
            proc.stdin.write(request.stdin.encode())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        timed_out = False
        try:
            proc.wait(timeout=request.timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        _kill_group(proc)
        proc.wait()
        out.join(timeout=5)
        err.join(timeout=5)
    stdout, verdict = extract_result(out.text)
    if timed_out:
        status = "timeout"
    elif verdict is None:
        status = "error"
    else:
        status = "ok" if verdict.get("passed") is True else "failed"
    return RunResult(
        status=status,
        exit_code=None if timed_out else proc.returncode,
        duration_ms=round((time.perf_counter() - started) * 1000, 1),
        stdout=stdout[-16000:],
        stderr=err.text[-16000:],
        result=verdict,
        truncated=out.truncated or err.truncated,
    )
