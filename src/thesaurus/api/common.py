"""Shared HTTP response helpers."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel


def envelope(data: Any, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    """Wrap data in the API response envelope."""
    body: dict[str, Any] = {"data": data}
    if meta is not None:
        body["meta"] = meta
    return body


def error(status_code: int, code: str, message: str) -> JSONResponse:
    """Build an error response with a stable shape."""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message}},
    )


def dump(value: Any) -> Any:
    """Serialize pydantic models and containers to JSON-safe values."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [dump(item) for item in value]
    if isinstance(value, dict):
        return {str(key): dump(item) for key, item in value.items()}
    return value


def group_records(records: list[dict[str, Any]], keys: list[str]) -> Any:
    """Group records into nested dictionaries."""
    if not keys:
        return records
    grouped: dict[str, Any] = {}
    for record in records:
        bucket = grouped
        for key in keys[:-1]:
            bucket = bucket.setdefault(str(record.get(key)), {})
        bucket.setdefault(str(record.get(keys[-1])), []).append(record)
    return grouped
