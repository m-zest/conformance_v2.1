"""Prompts sent to every candidate. The same text for every model, so answers are comparable."""

from __future__ import annotations

from .tasks import Task

SYSTEM = (
    "You are an expert software engineer. Solve the task. Reply with the complete solution in one "
    "fenced code block ({fence}) and nothing after the block."
)


def messages(task: Task) -> list[dict[str, str]]:
    fence = "```sql" if task.language == "sql" else "```python"
    return [{"role": "system", "content": SYSTEM.format(fence=fence)}, {"role": "user", "content": task.prompt}]
