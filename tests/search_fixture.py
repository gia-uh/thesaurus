"""Deterministic artifact fixture for runtime search tests."""

from __future__ import annotations

from pathlib import Path

from tests.fakes import build_config
from thesaurus.artifact.writer import write_artifact
from thesaurus.models import (
    Concept,
    Document,
    FieldRecord,
    Form,
    Link,
    Provenance,
    Relation,
    SourceInfo,
    View,
)
from thesaurus.normalize import normalize
from thesaurus.types import FormType, LinkSourceType, RelationType, Status


def build_search_artifact(tmp_path: Path) -> Path:
    artifact_id = "search-demo"
    path = tmp_path / artifact_id
    config = build_config(
        tmp_path,
        output={"path": str(path), "artifact_id": artifact_id},
    )
    provenance = Provenance(method="test")

    documents = [
        Document(
            id="doc-1",
            language="es",
            fields={
                "title": "Pabellón de robótica",
                "body": "Robots y drones para exteriores",
            },
            provenance=provenance,
        ),
        Document(
            id="doc-2",
            language="es",
            fields={
                "title": "Energía solar",
                "body": "Paneles solares y almacenamiento",
            },
            provenance=provenance,
        ),
        Document(
            id="doc-3",
            language="es",
            fields={
                "title": "Drones agrícolas",
                "body": "Vehículos aéreos no tripulados",
            },
            provenance=provenance,
        ),
        Document(
            id="doc-4",
            language="en",
            fields={
                "title": "Robotics pavilion",
                "body": "Robots and drones for outdoor use",
            },
            provenance=provenance,
        ),
    ]

    fields = [
        _field("doc-1", "title", "Pabellón de robótica", "es", provenance),
        _field("doc-1", "body", "Robots y drones para exteriores", "es", provenance),
        _field("doc-2", "title", "Energía solar", "es", provenance),
        _field("doc-2", "body", "Paneles solares y almacenamiento", "es", provenance),
        _field("doc-3", "title", "Drones agrícolas", "es", provenance),
        _field("doc-3", "body", "Vehículos aéreos no tripulados", "es", provenance),
        _field("doc-4", "title", "Robotics pavilion", "en", provenance),
        _field("doc-4", "body", "Robots and drones for outdoor use", "en", provenance),
    ]

    forms = [
        _form("doc-1", "title", "es", "robotica", FormType.TERM, provenance),
        _form("doc-1", "title", "es", "pabellon", FormType.TERM, provenance),
        _form(
            "doc-1",
            "title",
            "es",
            "pabellon de robotica",
            FormType.PARAPHRASE,
            provenance,
        ),
        _form("doc-1", "body", "es", "robots", FormType.TERM, provenance),
        _form("doc-1", "body", "es", "drones", FormType.TERM, provenance),
        _form("doc-1", "body", "es", "exteriores", FormType.TERM, provenance),
        _form(
            "doc-1",
            "body",
            "es",
            "drones para exteriores",
            FormType.QUERY,
            provenance,
        ),
        _form("doc-2", "title", "es", "energia", FormType.TERM, provenance),
        _form("doc-2", "title", "es", "solar", FormType.TERM, provenance),
        _form("doc-2", "title", "es", "energia solar", FormType.TERM, provenance),
        _form("doc-2", "body", "es", "paneles", FormType.TERM, provenance),
        _form(
            "doc-2", "body", "es", "almacenamiento", FormType.TERM, provenance
        ),
        _form(
            "doc-2",
            "title",
            "es",
            "rechazado",
            FormType.TERM,
            provenance,
            status=Status.REJECTED,
        ),
        _form("doc-3", "title", "es", "drones", FormType.TERM, provenance),
        _form("doc-3", "title", "es", "agricolas", FormType.TERM, provenance),
        _form("doc-3", "body", "es", "vehiculos", FormType.TERM, provenance),
        _form("doc-3", "body", "es", "aereos", FormType.TERM, provenance),
        _form("doc-4", "title", "en", "robotics", FormType.TERM, provenance),
        _form("doc-4", "title", "en", "pavilion", FormType.TERM, provenance),
        _form("doc-4", "body", "en", "robots", FormType.TERM, provenance),
        _form("doc-4", "body", "en", "drones", FormType.TERM, provenance),
        _form("doc-4", "body", "en", "outdoor", FormType.TERM, provenance),
    ]

    concepts = [
        Concept(
            id="concept-robotica",
            labels={"es": ["robótica"], "en": ["robotics"]},
            provenance=provenance,
        ),
        Concept(
            id="concept-drones",
            labels={"es": ["drones"], "en": ["drones"]},
            provenance=provenance,
        ),
    ]
    relations = [
        Relation(
            id="rel-robotica-drones",
            source_id="concept-robotica",
            target_id="concept-drones",
            type=RelationType.RELATED,
            weight=1.0,
            provenance=provenance,
        )
    ]
    links = [
        Link(
            id="link-doc-1-robotica",
            source_type=LinkSourceType.FIELD,
            source_id="field-doc-1-title",
            target_id="concept-robotica",
            provenance=provenance,
        ),
        Link(
            id="link-doc-3-drones",
            source_type=LinkSourceType.FIELD,
            source_id="field-doc-3-title",
            target_id="concept-drones",
            provenance=provenance,
        ),
    ]
    views = [
        View(id="default", statuses=[Status.PROPOSED, Status.APPROVED], max_depth=1),
        View(
            id="es-only",
            languages=["es"],
            statuses=[Status.PROPOSED, Status.APPROVED],
            max_depth=1,
        ),
        View(id="approved-only", statuses=[Status.APPROVED], max_depth=0),
    ]

    write_artifact(
        path=path,
        artifact_id=artifact_id,
        config=config,
        source=SourceInfo(
            path="inline",
            format="jsonl",
            adapter="test",
            records=len(documents),
        ),
        documents=documents,
        fields=fields,
        forms=forms,
        concepts=concepts,
        relations=relations,
        links=links,
        views=views,
        audit=[],
        warnings=[],
    )
    return path


def _field(
    document_id: str, path: str, text: str, language: str, provenance: Provenance
) -> FieldRecord:
    return FieldRecord(
        id=f"field-{document_id}-{path}",
        document_id=document_id,
        path=path,
        text=text,
        language=language,
    )


def _form(
    document_id: str,
    path: str,
    language: str,
    text: str,
    form_type: FormType,
    provenance: Provenance,
    *,
    status: Status = Status.PROPOSED,
) -> Form:
    return Form(
        id=f"form-{document_id}-{path}-{normalize(text).replace(' ', '-')}",
        field_id=f"field-{document_id}-{path}",
        document_id=document_id,
        language=language,
        type=form_type,
        text=text,
        normalized=normalize(text),
        provenance=provenance,
        status=status,
    )
