"""Internal schemas exchanged with construction-time model services."""

from __future__ import annotations

from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from thesaurus.types import RelationType


class GeneratedConcept(BaseModel):
    """A concept mentioned by a field."""

    label: str
    definition: str | None = None


class GeneratedRelation(BaseModel):
    """A relation between two concepts mentioned by a field."""

    source: str
    target: str
    type: RelationType = RelationType.RELATED


class GeneratedCandidates(BaseModel):
    """Model output for one field in one language."""

    paraphrases: list[str] = Field(default_factory=list)
    queries: list[str] = Field(default_factory=list)
    terms: list[str] = Field(default_factory=list)
    answer: str | None = None
    concepts: list[GeneratedConcept] = Field(default_factory=list)
    relations: list[GeneratedRelation] = Field(default_factory=list)


class TranslatedText(BaseModel):
    """One translated string, keyed by the caller."""

    key: str
    text: str


class TranslationBatch(BaseModel):
    """Model output for a translation request."""

    items: list[TranslatedText] = Field(default_factory=list)


@dataclass(slots=True)
class GenerationRequest:
    """Everything the generator needs for one field in one language."""

    field_id: str
    document_id: str
    field_path: str
    language: str
    text: str
    context: str
    metadata: dict[str, object] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    max_chars: int = 500


@dataclass(slots=True)
class TranslationRequest:
    """A batch of strings to translate into one language."""

    texts: dict[str, str]
    source_language: str
    target_language: str
    context: str | None = None
    glossary: dict[str, str] = field(default_factory=dict)
    preserve: list[str] = field(default_factory=list)
