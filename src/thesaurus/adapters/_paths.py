"""Path helpers shared by input adapters."""

from __future__ import annotations

from typing import Any


def get_path(data: Any, path: str | None) -> Any:
    """Read a dotted path from nested dictionaries."""
    if not path:
        return None
    current = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def matches(path: str, patterns: set[str]) -> bool:
    """Return whether a path is equal to or below any configured pattern."""
    return any(
        path == pattern
        or path.startswith(f"{pattern}.")
        or path.startswith(f"{pattern}[")
        for pattern in patterns
    )
