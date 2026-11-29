"""Deterministic identifiers and hashes."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def stable_id(prefix: str, *parts: Any, length: int = 12) -> str:
    """Build a stable, content-addressed identifier."""
    payload = "\x1f".join(str(part) for part in parts)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]
    return f"{prefix}-{digest}"


def config_hash(config: Any) -> str:
    """Hash the parts of the execution config that affect the artifact."""
    data = config.model_dump(
        mode="json",
        exclude={
            "input": {"path"},
            "output": {"path", "artifact_id", "overwrite"},
            "translation": {"glossary"},
            "cache": {"enabled", "path"},
        },
    )
    canonical = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def file_sha256(path) -> str:
    """Hash a file in chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
