from __future__ import annotations

import json
from pathlib import Path

from tests.fakes import build_config
from tests.search_fixture import build_search_artifact
from thesaurus.artifact import validate_artifact
from thesaurus.artifact.writer import write_artifact
from thesaurus.cli import main
from thesaurus.models import Document, FieldRecord, Provenance, SourceInfo


def test_valid_artifact_passes(tmp_path: Path) -> None:
    artifact = build_search_artifact(tmp_path)

    report = validate_artifact(artifact)

    assert report.valid
    assert report.errors == []
    assert report.counts["documents"] == 4
    assert report.counts["forms"] > 0


def test_hash_mismatch_and_missing_file(tmp_path: Path) -> None:
    artifact = build_search_artifact(tmp_path)
    with (artifact / "documents.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("\n")

    report = validate_artifact(artifact)

    assert not report.valid
    assert any(issue.code == "artifact_hash_mismatch" for issue in report.errors)

    (artifact / "forms.jsonl").unlink()
    missing = validate_artifact(artifact)
    assert not missing.valid
    assert any(issue.code == "missing_collection_file" for issue in missing.errors)


def test_dangling_references(tmp_path: Path) -> None:
    config = build_config(tmp_path, output={"path": str(tmp_path / "dangling")})
    provenance = Provenance(method="test")
    write_artifact(
        path=tmp_path / "dangling",
        artifact_id="dangling",
        config=config,
        source=SourceInfo(path="inline", format="jsonl", adapter="test", records=1),
        documents=[
            Document(
                id="doc-1",
                language="es",
                fields={"title": "Hola"},
                provenance=provenance,
            )
        ],
        fields=[
            FieldRecord(
                id="field-1",
                document_id="doc-missing",
                path="title",
                text="Hola",
                language="es",
            )
        ],
        forms=[],
        concepts=[],
        relations=[],
        links=[],
        views=[],
        audit=[],
        warnings=[],
    )

    report = validate_artifact(tmp_path / "dangling")

    assert not report.valid
    assert any(issue.code == "dangling_field_document" for issue in report.errors)


def test_duplicate_ids_and_count_mismatch(tmp_path: Path) -> None:
    config = build_config(tmp_path, output={"path": str(tmp_path / "duplicate")})
    provenance = Provenance(method="test")
    field = FieldRecord(
        id="field-1",
        document_id="doc-1",
        path="title",
        text="Hola",
        language="es",
    )
    write_artifact(
        path=tmp_path / "duplicate",
        artifact_id="duplicate",
        config=config,
        source=SourceInfo(path="inline", format="jsonl", adapter="test", records=1),
        documents=[
            Document(
                id="doc-1",
                language="es",
                fields={"title": "Hola"},
                provenance=provenance,
            )
        ],
        fields=[field, field.model_copy(update={"path": "body"})],
        forms=[],
        concepts=[],
        relations=[],
        links=[],
        views=[],
        audit=[],
        warnings=[],
    )

    report = validate_artifact(tmp_path / "duplicate")
    assert not report.valid
    assert any(issue.code == "duplicate_id" for issue in report.errors)

    manifest_path = tmp_path / "duplicate" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["counts"]["documents"] = 99
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    count_report = validate_artifact(tmp_path / "duplicate")
    assert any(issue.code == "count_mismatch" for issue in count_report.errors)


def test_validate_cli(tmp_path: Path, capsys) -> None:
    artifact = build_search_artifact(tmp_path)

    assert main(["validate", "--artifact", str(artifact)]) == 0
    assert "valid" in capsys.readouterr().out

    with (artifact / "forms.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("\n")

    assert main(["validate", "--artifact", str(artifact), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is False
