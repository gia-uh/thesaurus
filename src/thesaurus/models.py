"""Canonical records and artifact collections."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from thesaurus.types import FormType, LinkSourceType, RelationType, Status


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
    evidence: str | None = None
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


class Link(BaseModel):
    """A weighted link from a field or form to a concept."""

    id: str
    source_type: LinkSourceType
    source_id: str
    target_id: str
    weight: float = Field(default=1.0, ge=0.0)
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


class Bundle(BaseModel):
    """A document with its fields, forms, and graph neighborhood."""

    document: Document
    fields: list[FieldRecord] = Field(default_factory=list)
    forms: list[Form] = Field(default_factory=list)
    concepts: list[Concept] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)


class AuditEvent(BaseModel):
    """A traceable event emitted during compilation or review."""

    id: str = Field(default_factory=lambda: f"audit-{uuid.uuid4().hex[:12]}")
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
    warnings: list[str] = Field(default_factory=list)


class BuildProgress(BaseModel):
    """Progress event emitted by the compiler."""

    phase: str
    progress: float = Field(ge=0.0, le=1.0)
    message: str = ""
    counts: dict[str, int] = Field(default_factory=dict)


class CacheStats(BaseModel):
    """Hit and miss counters for the incremental build cache."""

    hits: int = 0
    misses: int = 0
    writes: int = 0
    errors: int = 0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


class BuildResult(BaseModel):
    """Outcome of a compiler run."""

    artifact_id: str
    path: Path
    manifest: Manifest
    counts: dict[str, int]
    warnings: list[str] = Field(default_factory=list)
    cache: CacheStats | None = None
    started_at: datetime
    finished_at: datetime
    duration_ms: int


class ServerInfo(BaseModel):
    """A running Artifact API instance."""

    server_id: str
    url: str
    root: str
    port: int
    artifacts: list[str] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
