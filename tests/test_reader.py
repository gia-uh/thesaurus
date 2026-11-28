from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.fakes import compile_fixture
from thesaurus.artifact import Artifact
from thesaurus.models import Record


def sample_records() -> list[Record]:
    return [
        Record(
            id="doc-1",
            language="es",
            fields={"title": "Pabellón de robótica", "body": "Robots y drones"},
        ),
        Record(
            id="doc-2",
            language="es",
            fields={"title": "Pabellón de energía", "body": "Paneles solares"},
        ),
    ]


async def test_reader_access(tmp_path: Path) -> None:
    result, _, _, _ = await compile_fixture(tmp_path, sample_records())
    artifact = Artifact.open(result.path)

    assert artifact.artifact_id == "artifact"
    assert artifact.manifest.counts["documents"] == 2
    assert len(artifact.documents) == 2
    assert artifact.documents.get("doc-1").fields["title"] == "Pabellón de robótica"
    assert artifact.documents.get("missing") is None

    forms = artifact.forms.filter(document_id="doc-1")
    assert forms
    assert all(form.document_id == "doc-1" for form in forms)
    assert artifact.forms.filter(language="en", type="term")
    assert len(artifact.forms.by("language")["es"]) == len(
        artifact.forms.filter(language="es")
    )
    assert artifact.forms.where(lambda form: form.type == "answer")

    bundle = artifact.bundle("doc-1")
    assert bundle is not None
    assert len(bundle.fields) == 2
    assert bundle.forms
    assert bundle.links
    assert bundle.concepts
    assert artifact.bundle("missing") is None

    partial = artifact.bundle("doc-1", include={"fields"})
    assert partial is not None
    assert partial.forms == []
    assert partial.concepts == []


async def test_reader_rejects_invalid_artifact(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        Artifact.open(tmp_path / "missing")

    invalid = tmp_path / "invalid"
    invalid.mkdir()
    (invalid / "manifest.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid manifest"):
        Artifact.open(invalid)


async def test_reader_surfaces_corrupt_jsonl(tmp_path: Path) -> None:
    result, _, _, _ = await compile_fixture(tmp_path, sample_records())
    with (result.path / "documents.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("{not json}\n")

    artifact = Artifact.open(result.path)
    with pytest.raises(ValueError, match="documents.jsonl line"):
        artifact.documents.all()


async def test_build_requires_overwrite(tmp_path: Path) -> None:
    from tests.fakes import FakeEmbedder, FakeGenerator, FakeTranslator, build_config
    from thesaurus.compiler import Compiler

    config = build_config(tmp_path)
    compiler = Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    )
    await compiler.build(sample_records())
    with pytest.raises(FileExistsError):
        await compiler.build(sample_records())

    config.output.overwrite = True
    result = await compiler.build(sample_records())
    assert result.path == config.output.path
    assert json.loads((result.path / "manifest.json").read_text())["artifact_id"] == "artifact"
