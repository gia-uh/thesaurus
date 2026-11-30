"""Structural and referential validation for compiled artifacts."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from thesaurus.artifact.reader import COLLECTIONS, Artifact
from thesaurus.ids import file_sha256
from thesaurus.normalize import normalize
from thesaurus.types import LinkSourceType


class ValidationIssue(BaseModel):
    """One problem found in an artifact."""

    level: Literal["error", "warning"]
    code: str
    message: str


class ValidationReport(BaseModel):
    """Result of validating one artifact directory."""

    path: str
    artifact_id: str | None = None
    format_version: str | None = None
    valid: bool
    counts: dict[str, int] = Field(default_factory=dict)
    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]


def validate_artifact(path: str | Path) -> ValidationReport:
    """Validate files, counts, ids, and foreign keys in an artifact."""
    source = Path(path)
    target = source
    issues: list[ValidationIssue] = []
    try:
        artifact = Artifact.open(source, validate_bundle=False)
        manifest = artifact.manifest
        target = artifact.path
    except Exception as exc:  # noqa: BLE001 - validation must report, not raise
        return ValidationReport(
            path=str(target),
            valid=False,
            issues=[
                ValidationIssue(
                    level="error",
                    code="invalid_manifest",
                    message=str(exc),
                )
            ],
        )

    report = ValidationReport(
        path=str(source),
        artifact_id=manifest.artifact_id,
        format_version=manifest.format_version,
        valid=True,
    )
    if manifest.format_version != "1.0":
        _error(
            issues,
            "unsupported_format",
            f"unsupported format version: {manifest.format_version}",
        )

    listed: set[str] = set()
    for entry in manifest.files:
        if Path(entry.path).name != entry.path:
            _error(
                issues,
                "unsafe_file_path",
                f"manifest file path must be a basename: {entry.path}",
            )
        if entry.collection in listed:
            _error(
                issues,
                "duplicate_file_entry",
                f"collection listed twice: {entry.collection}",
            )
        listed.add(entry.collection)
        file_path = target / entry.path
        if not file_path.is_file():
            _error(
                issues,
                "missing_collection_file",
                f"missing file for {entry.collection}: {entry.path}",
            )
            continue
        digest = file_sha256(file_path)
        if digest != entry.sha256:
            _error(
                issues,
                "artifact_hash_mismatch",
                f"hash mismatch for {entry.path}",
            )

    records_by_collection: dict[str, list] = {}
    for name in COLLECTIONS:
        if name not in listed:
            _warning(
                issues,
                "unlisted_collection",
                f"collection is not listed in the manifest: {name}",
            )
        try:
            collection = artifact.collection(name)
            records = collection.all()
        except Exception as exc:  # noqa: BLE001 - report the broken collection
            _error(issues, "invalid_collection", f"{name}: {exc}")
            continue
        records_by_collection[name] = records
        report.counts[name] = len(records)
        _check_ids(issues, name, records)

    for name, expected in manifest.counts.items():
        actual = report.counts.get(name)
        if actual is not None and actual != expected:
            _error(
                issues,
                "count_mismatch",
                f"{name}: manifest says {expected}, file has {actual}",
            )

    _check_references(issues, records_by_collection)
    report.issues = issues
    report.valid = not any(issue.level == "error" for issue in issues)
    artifact.close()
    return report


def _check_ids(issues: list[ValidationIssue], collection: str, records: list) -> None:
    counts = Counter(record.id for record in records)
    for record_id, count in sorted(counts.items()):
        if count > 1:
            _error(
                issues,
                "duplicate_id",
                f"{collection}: id {record_id!r} appears {count} times",
            )


def _check_references(
    issues: list[ValidationIssue], collections: dict[str, list]
) -> None:
    documents = {document.id: document for document in collections.get("documents", [])}
    fields = {field.id: field for field in collections.get("fields", [])}
    forms = {form.id: form for form in collections.get("forms", [])}
    concepts = {concept.id: concept for concept in collections.get("concepts", [])}

    for document in documents.values():
        if not document.fields:
            _warning(
                issues,
                "empty_document",
                f"document {document.id!r} has no fields",
            )

    for field in fields.values():
        if field.document_id not in documents:
            _error(
                issues,
                "dangling_field_document",
                f"field {field.id!r} references missing document {field.document_id!r}",
            )
        if not field.text.strip():
            _warning(
                issues,
                "empty_field",
                f"field {field.id!r} has empty text",
            )

    for form in forms.values():
        field = fields.get(form.field_id)
        if field is None:
            _error(
                issues,
                "dangling_form_field",
                f"form {form.id!r} references missing field {form.field_id!r}",
            )
        elif field.document_id != form.document_id:
            _error(
                issues,
                "form_document_mismatch",
                f"form {form.id!r} document does not match its field",
            )
        if form.document_id not in documents:
            _error(
                issues,
                "dangling_form_document",
                f"form {form.id!r} references missing document {form.document_id!r}",
            )
        if normalize(form.text) != form.normalized:
            _warning(
                issues,
                "form_normalization_mismatch",
                f"form {form.id!r} normalized text is stale",
            )

    for concept in concepts.values():
        if not any(labels for labels in concept.labels.values()):
            _warning(
                issues,
                "empty_concept",
                f"concept {concept.id!r} has no labels",
            )

    for relation in collections.get("relations", []):
        if relation.source_id not in concepts:
            _error(
                issues,
                "dangling_relation_source",
                f"relation {relation.id!r} references missing concept {relation.source_id!r}",
            )
        if relation.target_id not in concepts:
            _error(
                issues,
                "dangling_relation_target",
                f"relation {relation.id!r} references missing concept {relation.target_id!r}",
            )
        if relation.source_id == relation.target_id:
            _warning(
                issues,
                "self_relation",
                f"relation {relation.id!r} points to itself",
            )

    for link in collections.get("links", []):
        if link.target_id not in concepts:
            _error(
                issues,
                "dangling_link_concept",
                f"link {link.id!r} references missing concept {link.target_id!r}",
            )
        if link.source_type == LinkSourceType.FIELD and link.source_id not in fields:
            _error(
                issues,
                "dangling_link_field",
                f"link {link.id!r} references missing field {link.source_id!r}",
            )
        if link.source_type == LinkSourceType.FORM and link.source_id not in forms:
            _error(
                issues,
                "dangling_link_form",
                f"link {link.id!r} references missing form {link.source_id!r}",
            )

    paths = {field.path for field in fields.values()}
    for view in collections.get("views", []):
        for path in view.field_paths or []:
            if path not in paths:
                _error(
                    issues,
                    "unknown_view_field_path",
                    f"view {view.id!r} references unknown field path {path!r}",
                )


def _error(issues: list[ValidationIssue], code: str, message: str) -> None:
    issues.append(ValidationIssue(level="error", code=code, message=message))


def _warning(issues: list[ValidationIssue], code: str, message: str) -> None:
    issues.append(ValidationIssue(level="warning", code=code, message=message))
