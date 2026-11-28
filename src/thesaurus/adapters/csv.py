"""CSV input adapter."""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Iterator

from thesaurus.adapters._paths import matches
from thesaurus.adapters.base import InputAdapter
from thesaurus.config import CompilerConfig
from thesaurus.models import Record


class CsvAdapter(InputAdapter):
    """Read a CSV file where each row is a document."""

    name = "csv"

    def read(self, config: CompilerConfig) -> Iterator[Record]:
        cfg = config.input
        with cfg.path.open("r", encoding=cfg.encoding, newline="") as handle:
            reader = csv.DictReader(handle, delimiter=cfg.csv.delimiter)
            for row in reader:
                yield self._to_record(row, config)

    def _to_record(self, row: dict[str, str], config: CompilerConfig) -> Record:
        cfg = config.input
        original = {
            key: (value or "").strip()
            for key, value in row.items()
            if key is not None
        }

        record_id = original.get(cfg.id_path, "")
        language = original.get(cfg.language_path, "") if cfg.language_path else ""

        fields: dict[str, str] = {}
        translations: dict[str, dict[str, str]] = {}
        metadata: dict[str, str] = {}
        metadata_paths = set(cfg.metadata_paths)

        for column, value in original.items():
            if column in {cfg.id_path, cfg.language_path}:
                continue
            if not value:
                continue

            parsed = _parse_translation_column(column, cfg.csv.translation_suffix)
            if parsed:
                lang, base = parsed
                translations.setdefault(lang, {})[base] = value
                continue

            if matches(column, metadata_paths):
                metadata[column] = value
                continue
            if cfg.field_paths and not matches(column, set(cfg.field_paths)):
                continue
            if matches(column, set(cfg.exclude_paths)):
                continue
            fields[column] = value

        return Record(
            id=record_id or _row_id(original),
            language=language or config.languages.source,
            fields=fields,
            translations=translations,
            metadata=metadata,
            source=original if cfg.keep_source else None,
        )


def _parse_translation_column(column: str, template: str) -> tuple[str, str] | None:
    """Split ``title__en`` into ``("en", "title")`` for a ``__{lang}`` template."""
    if "{lang}" not in template:
        return None

    before, _, after = template.partition("{lang}")
    if after and not column.endswith(after):
        return None

    body = column[: -len(after)] if after else column
    index = body.rfind(before)
    if index < 0:
        return None

    language = body[index + len(before) :]
    base = body[:index]
    if not language or not base:
        return None
    return language, base


def _row_id(row: dict[str, str]) -> str:
    canonical = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]
    return f"doc-{digest}"
