"""Public models for runtime search."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class SearchMode(StrEnum):
    """Query expansion mode."""

    FUZZY = "fuzzy"
    PREFIX = "prefix"
    EXACT = "exact"


class MatchReason(StrEnum):
    """Why a query term was added."""

    EXACT = "exact"
    PREFIX = "prefix"
    FUZZY = "fuzzy"
    EXPANSION = "expansion"
    SYNONYM = "synonym"
    PHRASE = "phrase"


class Highlight(BaseModel):
    """A matched span inside a snippet."""

    term: str
    start: int
    end: int


class QueryTerm(BaseModel):
    """A normalized term used to score the index."""

    term: str
    weight: float
    reason: MatchReason
    source: str
    edit_distance: int | None = None
    similarity: float | None = None
    concept_id: str | None = None


class FieldMatch(BaseModel):
    """A field that contributed to a document hit."""

    field_id: str
    path: str
    language: str
    text: str
    score: float
    matched_terms: list[str] = Field(default_factory=list)
    matched_forms: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    snippet: str | None = None
    highlights: list[Highlight] = Field(default_factory=list)


class SearchHit(BaseModel):
    """One ranked document."""

    document_id: str
    language: str
    score: float
    matched_terms: list[str] = Field(default_factory=list)
    fields: list[FieldMatch] = Field(default_factory=list)


class IndexStats(BaseModel):
    """Size of the in-memory index."""

    documents: int
    fields: int
    forms: int
    units: int
    terms: int


class SearchResponse(BaseModel):
    """Complete response for one query."""

    query: str
    mode: SearchMode
    total: int
    offset: int
    limit: int
    hits: list[SearchHit] = Field(default_factory=list)
    query_terms: list[QueryTerm] = Field(default_factory=list)
    facets: dict[str, dict[str, int]] = Field(default_factory=dict)
    next_offset: int | None = None
    previous_offset: int | None = None
    index: IndexStats
    took_ms: float
