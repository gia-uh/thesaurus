"""Optional translation glossary loaded from YAML."""

from __future__ import annotations

from pathlib import Path

import yaml


class Glossary:
    """Source-term to target-language translations.

    The file is a mapping of source terms to per-language translations::

        robótica:
          en: robotics
          fr: robotique
    """

    def __init__(self, entries: dict[str, dict[str, str]] | None = None) -> None:
        self._entries = entries or {}

    @classmethod
    def load(cls, path: Path | None) -> Glossary:
        if path is None:
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError("glossary root must be a mapping")
        entries: dict[str, dict[str, str]] = {}
        for term, value in data.items():
            if isinstance(value, dict):
                entries[str(term)] = {
                    str(language): str(translation)
                    for language, translation in value.items()
                    if translation is not None
                }
        return cls(entries)

    def for_text(self, text: str, target_language: str) -> dict[str, str]:
        """Return the entries whose source term appears in the text."""
        lowered = text.casefold()
        matched: dict[str, str] = {}
        for source, translations in self._entries.items():
            if source.casefold() in lowered and target_language in translations:
                matched[source] = translations[target_language]
        return matched
