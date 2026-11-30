"""Review and approval workflow for compiled artifacts.

Reviews are applied in the generation plane. The source artifact is never
mutated; a new artifact is written with updated statuses and audit events.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from thesaurus.artifact.reader import Artifact
from thesaurus.artifact.validate import validate_artifact
from thesaurus.artifact.writer import write_artifact
from thesaurus.config import CompilerConfig
from thesaurus.models import AuditEvent
from thesaurus.types import Status

Kind = Literal["form", "concept", "relation", "link"]


class ReviewDecision(BaseModel):
    """One status change requested by a reviewer."""

    target_type: Kind
    target_id: str
    status: Status
    reviewer: str = "reviewer"
    note: str | None = None

    @model_validator(mode="after")
    def _status_is_reviewable(self) -> ReviewDecision:
        if self.status not in {Status.APPROVED, Status.REJECTED}:
            raise ValueError("review status must be approved or rejected")
        return self


class ReviewReport(BaseModel):
    """Outcome of applying review decisions."""

    source: str
    output: str
    applied: int
    counts: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    valid: bool = True


def load_decisions(path: str | Path) -> list[ReviewDecision]:
    """Read a JSON list of review decisions."""
    import json

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("review decisions must be a JSON list")
    return [ReviewDecision.model_validate(item) for item in raw]


def apply_reviews(
    source: str | Path,
    decisions: list[ReviewDecision],
    output: str | Path,
    *,
    overwrite: bool = False,
    validate_source: bool = True,
) -> ReviewReport:
    """Write a reviewed copy of an artifact.

    The source can be an artifact directory or a tar.gz bundle. The output is a
    complete artifact directory; it is validated before being returned.
    """
    if not decisions:
        raise ValueError("at least one review decision is required")

    source_path = Path(source)
    output_path = Path(output)
    if source_path.resolve() == output_path.resolve():
        raise ValueError("review output must be a different path from the source")
    if validate_source:
        report = validate_artifact(source_path)
        if not report.valid:
            errors = "; ".join(
                f"{issue.code}: {issue.message}" for issue in report.errors
            )
            raise ValueError(f"source artifact is invalid: {errors}")

    with Artifact.open(source_path) as artifact:
        manifest = artifact.manifest
        documents = artifact.documents.all()
        fields = artifact.fields.all()
        forms = artifact.forms.all()
        concepts = artifact.concepts.all()
        relations = artifact.relations.all()
        links = artifact.links.all()
        views = artifact.views.all()
        audit = artifact.audit.all()

        collections = {
            "form": {record.id: record for record in forms},
            "concept": {record.id: record for record in concepts},
            "relation": {record.id: record for record in relations},
            "link": {record.id: record for record in links},
        }
        seen: dict[tuple[str, str], Status] = {}
        errors: list[str] = []
        review_audit: list[AuditEvent] = []
        for decision in decisions:
            key = (decision.target_type, decision.target_id)
            if key in seen:
                if seen[key] != decision.status:
                    errors.append(
                        f"conflicting decisions for {decision.target_type} "
                        f"{decision.target_id}"
                    )
                continue
            seen[key] = decision.status
            target = collections[decision.target_type].get(decision.target_id)
            if target is None:
                errors.append(
                    f"unknown {decision.target_type}: {decision.target_id}"
                )
                continue
            target.status = decision.status
            review_audit.append(
                AuditEvent(
                    event=f"review_{decision.status.value}",
                    target_id=decision.target_id,
                    actor=decision.reviewer,
                    details={
                        "target_type": decision.target_type,
                        "note": decision.note,
                    },
                )
            )
        if errors:
            raise ValueError("; ".join(errors))

        config = CompilerConfig.model_validate(manifest.config)
        config.output.path = output_path
        config.output.artifact_id = manifest.artifact_id
        config.output.overwrite = overwrite

        source_info = manifest.source
        manifest_warnings = manifest.warnings
        created_manifest = write_artifact(
            path=output_path,
            artifact_id=manifest.artifact_id,
            config=config,
            source=source_info,
            documents=documents,
            fields=fields,
            forms=forms,
            concepts=concepts,
            relations=relations,
            links=links,
            views=views,
            audit=[*audit, *review_audit],
            warnings=manifest_warnings,
        )
        reviewed = validate_artifact(output_path)
        if not reviewed.valid:
            shutil.rmtree(output_path, ignore_errors=True)
            errors = "; ".join(
                f"{issue.code}: {issue.message}" for issue in reviewed.errors
            )
            raise ValueError(f"reviewed artifact is invalid: {errors}")

    return ReviewReport(
        source=str(source_path),
        output=str(output_path),
        applied=len(seen),
        counts=created_manifest.counts,
        warnings=created_manifest.warnings,
        valid=reviewed.valid,
    )
