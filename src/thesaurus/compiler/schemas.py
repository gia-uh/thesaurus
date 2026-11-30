"""Internal schemas exchanged with construction-time model services."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

from pydantic import BaseModel, Field, create_model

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


@lru_cache(maxsize=32)
def candidate_model(enabled: tuple[str, ...]) -> type[BaseModel]:
    """Build a response model containing only the requested output fields."""
    fields: dict[str, tuple] = {}
    if "paraphrases" in enabled:
        fields["paraphrases"] = (list[str], Field(default_factory=list))
    if "queries" in enabled:
        fields["queries"] = (list[str], Field(default_factory=list))
    if "terms" in enabled:
        fields["terms"] = (list[str], Field(default_factory=list))
    if "answer" in enabled:
        fields["answer"] = (str | None, None)
    if "concepts" in enabled:
        fields["concepts"] = (list[GeneratedConcept], Field(default_factory=list))
    if "relations" in enabled:
        fields["relations"] = (list[GeneratedRelation], Field(default_factory=list))
    return create_model("GeneratedCandidatesResponse", **fields)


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
    include_concepts: bool = True
    include_relations: bool = True
    max_concepts: int = 3
    max_relations: int = 3


@dataclass(slots=True)
class TranslationRequest:
    """A batch of strings to translate into one language."""

    texts: dict[str, str]
    source_language: str
    target_language: str
    context: str | None = None
    glossary: dict[str, str] = field(default_factory=dict)
    preserve: list[str] = field(default_factory=list)
