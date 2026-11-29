"""Query text normalization and phrase extraction."""

from __future__ import annotations

import re

from thesaurus.normalize import normalize

_TOKEN = re.compile(r"\w+", re.UNICODE)
_QUOTED = re.compile(r'"([^"]+)"')


def tokenize(text: str) -> list[str]:
    """Normalize text and return word tokens."""
    return _TOKEN.findall(normalize(text))


def normalize_text(text: str) -> str:
    """Normalize text for phrase containment checks."""
    return " ".join(normalize(text).split())


def extract_phrases(query: str) -> tuple[str, list[str]]:
    """Split quoted phrases from the query and normalize both parts."""
    phrases = [normalize_text(match) for match in _QUOTED.findall(query)]
    remainder = _QUOTED.sub(" ", query)
    return remainder, [phrase for phrase in phrases if phrase]
