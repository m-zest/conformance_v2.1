"""Find the solution inside a model answer."""

from __future__ import annotations

import re

_FENCE = re.compile(r"```[ \t]*([A-Za-z0-9_+.\-]*)[^\n]*\n(.*?)```", re.S)
_ALIASES = {"python": {"python", "py", "python3"}, "sql": {"sql", "sqlite", "postgresql"}}


def code_blocks(text: str) -> list[tuple[str, str]]:
    blocks = [(lang.lower(), body) for lang, body in _FENCE.findall(text)]
    if not blocks and "```" in text:  # an answer cut off before its closing fence
        _, _, rest = text.partition("```")
        lang, _, body = rest.partition("\n")
        blocks = [(lang.strip().lower(), body)]
    return blocks


def extract_code(text: str, language: str = "python", entry_point: str | None = None) -> str:
    """The code block that most likely holds the solution, or the whole answer if it has none: the last
    block that defines the requested function, otherwise the longest block in the requested language."""
    blocks = code_blocks(text or "")
    if not blocks:
        return (text or "").strip()
    aliases = _ALIASES.get(language, {language})
    preferred = (
        [b for lang, b in blocks if lang in aliases] or [b for lang, b in blocks if not lang] or [b for _, b in blocks]
    )
    if entry_point:
        pattern = re.compile(rf"^\s*(async\s+def|def|class)\s+{re.escape(entry_point)}\b", re.M)
        defining = [b for b in preferred if pattern.search(b)]
        if defining:
            # The last block that defines the function is the final answer: models that notice a
            # mistake ("Let me fix that") repeat the whole function in a new block.
            return defining[-1].strip()
    return max(preferred, key=len).strip()


def prompt_imports(prompt: str) -> str:
    """Import lines at the top of a function prompt, to prepend to an answer that dropped them."""
    lines = []
    for line in prompt.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            lines.append(stripped)
        elif stripped.startswith(("def ", "class ", "@")):
            break
    return "\n".join(lines)
