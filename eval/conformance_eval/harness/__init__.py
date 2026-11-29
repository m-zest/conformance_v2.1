"""Grading scripts that run inside the sandbox. Each is self-contained: the sandbox only gets the file."""

from __future__ import annotations

from pathlib import Path


def script(name: str) -> str:
    return (Path(__file__).parent / f"{name}.py").read_text(encoding="utf-8")
