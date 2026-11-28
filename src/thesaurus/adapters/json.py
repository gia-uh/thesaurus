"""JSON and JSONL input adapter."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from thesaurus.adapters._paths import get_path, matches
from thesaurus.adapters.base import InputAdapter
from thesaurus.config import CompilerConfig, InputConfig
from thesaurus.models import Record
from thesaurus.types import ArrayMode, InputFormat


class JsonAdapter(InputAdapter):
    """Read a JSON document, a JSON array, or JSON Lines."""

    name = "json"

    def read(self, config: CompilerConfig) -> Iterator[Record]:
        path = config.input.path
        fmt = config.input.format
        if fmt == InputFormat.AUTO:
            fmt = InputFormat.JSONL if path.suffix.lower() == ".jsonl" else InputFormat.JSON
        for raw in self._load(path, fmt, config.input.encoding):
            yield self._to_record(raw, config)

    def _load(self, path: Path, fmt: InputFormat, encoding: str) -> Iterator[Any]:
        if fmt == InputFormat.JSONL:
            with path.open("r", encoding=encoding) as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        yield json.loads(line)
            return

        with path.open("r", encoding=encoding) as handle:
            data = json.load(handle)
        if isinstance(data, list):
            yield from data
        else:
            yield data

    def _to_record(self, raw: Any, config: CompilerConfig) -> Record:
        if not isinstance(raw, dict):
            raw = {"value": raw}

        cfg = config.input
        id_value = get_path(raw, cfg.id_path)
        language_value = get_path(raw, cfg.language_path) if cfg.language_path else None
        translations = (
            get_path(raw, cfg.translations_path) if cfg.translations_path else None
        )

        metadata: dict[str, Any] = {}
        reserved = {cfg.id_path}
        if cfg.language_path:
            reserved.add(cfg.language_path)
        if cfg.translations_path:
            reserved.add(cfg.translations_path)

        for path in cfg.metadata_paths:
            value = get_path(raw, path)
            if value is not None:
                metadata[path] = value
                reserved.add(path)

        if isinstance(raw.get("metadata"), dict):
            metadata.update(raw["metadata"])
            reserved.add("metadata")

        fields: dict[str, str] = {}
        _flatten(raw, "", cfg, reserved, fields, metadata)

        return Record(
            id=str(id_value) if id_value is not None else _content_id(raw),
            language=str(language_value) if language_value else config.languages.source,
            fields=fields,
            translations=translations if isinstance(translations, dict) else {},
            metadata=metadata,
            source=raw if cfg.keep_source else None,
        )


def _flatten(
    value: Any,
    prefix: str,
    config: InputConfig,
    reserved: set[str],
    fields: dict[str, str],
    metadata: dict[str, Any],
) -> None:
    if prefix and matches(prefix, reserved):
        return
    if prefix and matches(prefix, set(config.exclude_paths)):
        return

    if isinstance(value, dict):
        for key, item in value.items():
            path = f"{prefix}.{key}" if prefix else key
            _flatten(item, path, config, reserved, fields, metadata)
        return

    if isinstance(value, list):
        if config.array_mode == ArrayMode.JOIN:
            if value and all(isinstance(item, str) for item in value):
                text = " ".join(item for item in value if item.strip())
                if text:
                    fields[prefix] = text
            elif value:
                metadata[prefix] = value
            return
        if config.array_mode == ArrayMode.FIRST:
            if value:
                _flatten(value[0], prefix, config, reserved, fields, metadata)
            return
        for index, item in enumerate(value):
            _flatten(item, f"{prefix}[{index}]", config, reserved, fields, metadata)
        return

    if config.field_paths and not matches(prefix, set(config.field_paths)):
        return

    if isinstance(value, str):
        if value.strip():
            fields[prefix] = value
    elif value is not None:
        metadata[prefix] = value


def _content_id(raw: Any) -> str:
    canonical = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"doc-{digest}"
