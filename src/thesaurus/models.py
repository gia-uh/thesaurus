"""Canonical records and artifact collections."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from thesaurus.types import FormType, RelationType, Status


class Provenance(BaseModel):
    """Where a derived value came from."""

    method: str
    model: str | None = None
    config_hash: str | None = None
    source_language: str | None = None
    translated_from: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Record(BaseModel):
    """Canonical input record produced by an adapter."""

    id: str
    language: str
    fields: dict[str, str]
    translations: dict[str, dict[str, str]] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: dict[str, Any] | None = None


class Translation(BaseModel):
    """A translated field value."""

    text: str
    status: Status = Status.PROPOSED
    provenance: Provenance


class Document(BaseModel):
    """Original document and its canonical fields."""

    id: str
    language: str
    fields: dict[str, str]
    translations: dict[str, dict[str, str]] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    source: dict[str, Any] | None = None
    provenance: Provenance


class FieldRecord(BaseModel):
    """A single text field with its translations."""

    id: str
    document_id: str
    path: str
    text: str
    language: str
    translations: dict[str, Translation] = Field(default_factory=dict)


class Scores(BaseModel):
    """Selection scores for a generated form."""

    semantic_similarity: float | None = None
    diversity: float | None = None
    threshold: float | None = None
    rank: int | None = None


class Form(BaseModel):
    """A generated retrieval form."""

    id: str
    field_id: str
    document_id: str
    language: str
    type: FormType
    text: str
    normalized: str
    scores: Scores = Field(default_factory=Scores)
    provenance: Provenance
    status: Status = Status.PROPOSED


class Concept(BaseModel):
    """A reusable concept with labels per language."""

    id: str
    labels: dict[str, list[str]]
    definition: str | None = None
    provenance: Provenance
    status: Status = Status.PROPOSED


class Relation(BaseModel):
    """A typed relation between two concepts."""

    id: str
    source_id: str
    target_id: str
    type: RelationType
    weight: float = Field(default=1.0, ge=0.0)
    context: str | None = None
    provenance: Provenance
    status: Status = Status.PROPOSED


class View(BaseModel):
    """A named projection over the artifact."""

    id: str
    languages: list[str] | None = None
    field_paths: list[str] | None = None
    form_types: list[FormType] | None = None
    relation_types: list[RelationType] | None = None
    statuses: list[Status] = Field(default_factory=lambda: [Status.APPROVED])
    max_depth: int = Field(default=1, ge=0)
    weights: dict[str, float] = Field(default_factory=dict)


class AuditEvent(BaseModel):
    """A traceable event emitted during compilation or review."""

    event: str
    target_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    actor: str = "compiler"
    details: dict[str, Any] = Field(default_factory=dict)


class FileEntry(BaseModel):
    """A file listed in the artifact manifest."""

    path: str
    collection: str
    sha256: str
    records: int = Field(ge=0)


class SourceInfo(BaseModel):
    """Input source recorded in the manifest."""

    path: str
    format: str
    adapter: str
    records: int = Field(ge=0)


class LanguagesInfo(BaseModel):
    """Languages recorded in the manifest."""

    source: str
    targets: list[str]
    produced: list[str]


class ModelsInfo(BaseModel):
    """Models recorded in the manifest."""

    llm: str
    embedding: str
    base_url: str | None = None


class Manifest(BaseModel):
    """Artifact entry point."""

    format_version: Literal["1.0"] = "1.0"
    artifact_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    source: SourceInfo
    languages: LanguagesInfo
    models: ModelsInfo
    config: dict[str, Any]
    counts: dict[str, int] = Field(default_factory=dict)
    files: list[FileEntry] = Field(default_factory=list)
