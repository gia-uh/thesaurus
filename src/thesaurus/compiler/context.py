"""Deterministic context assembly for field generation."""

from __future__ import annotations

import json
import re

from thesaurus.config import CompilerConfig
from thesaurus.models import Record
from thesaurus.normalize import normalize
from thesaurus.types import ContextMode

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"\w+", re.UNICODE)


def _terms(text: str) -> set[str]:
    return {token for token in _WORD.findall(normalize(text)) if len(token) > 2}


class ContextBuilder:
    """Render the context sent to the generator for a field."""

    def __init__(self, config: CompilerConfig) -> None:
        self._config = config
        self._budget = config.context.max_tokens * 4

    def build(self, record: Record, path: str, text: str) -> str:
        mode = self._config.context.mode
        if mode == ContextMode.FIELD:
            return ""
        rendered = self._render(record, exclude=path)
        if mode == ContextMode.DOCUMENT:
            return rendered[: self._budget]
        return self._auto(record, path, text, rendered)

    def _auto(self, record: Record, path: str, text: str, rendered: str) -> str:
        if len(rendered) <= self._budget:
            return rendered

        header = f"Document {record.id} (language {record.language})"
        parts: list[str] = [header, "Summary:"]
        summary_budget = self._budget // 2
        summary: list[str] = []
        used = 0
        for sibling_path, sibling_text in record.fields.items():
            if sibling_path == path:
                continue
            sentence = _SENTENCE.split(sibling_text.strip())[0]
            line = f"- {sibling_path}: {sentence[:240]}"
            if used + len(line) > summary_budget:
                break
            summary.append(line)
            used += len(line)
        parts.extend(summary)

        siblings = self._relevant_siblings(record, path, text)
        if siblings:
            parts.append("Relevant fields:")
            for sibling_path, sibling_text in siblings:
                parts.append(f"- {sibling_path}: {sibling_text[:400]}")

        if record.metadata:
            metadata = json.dumps(record.metadata, ensure_ascii=False, sort_keys=True)
            parts.append(f"Metadata: {metadata[:600]}")

        if self._config.context.include_field_id:
            parts.append(f"Field id: {path}")

        return "\n".join(parts)[: self._budget]

    def _relevant_siblings(
        self, record: Record, path: str, text: str, limit: int = 3
    ) -> list[tuple[str, str]]:
        target = _terms(text)
        scored: list[tuple[float, str, str]] = []
        for sibling_path, sibling_text in record.fields.items():
            if sibling_path == path:
                continue
            overlap = len(target & _terms(sibling_text))
            if overlap:
                scored.append((overlap / max(len(target), 1), sibling_path, sibling_text))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [(sibling_path, sibling_text) for _, sibling_path, sibling_text in scored[:limit]]

    def _render(self, record: Record, *, exclude: str | None = None) -> str:
        lines = [f"Document {record.id} (language {record.language})"]
        for path, text in record.fields.items():
            if path == exclude:
                continue
            lines.append(f"{path}: {text}")
        if record.metadata:
            metadata = json.dumps(record.metadata, ensure_ascii=False, sort_keys=True)
            lines.append(f"Metadata: {metadata}")
        return "\n".join(lines)
