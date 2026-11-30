from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.fakes import (
    FakeEmbedder,
    FakeGenerator,
    FakeTranslator,
    build_config,
)
from thesaurus import Artifact
from thesaurus.api.serve.app import create_serve_app
from thesaurus.artifact import validate_artifact
from thesaurus.compiler import Compiler
from thesaurus.compiler.graph import ConceptMention, build_graph
from thesaurus.compiler.schemas import candidate_model
from thesaurus.models import Record
from thesaurus.types import FormType
from thesaurus_search import SearchClient


def one_record() -> list[Record]:
    return [
        Record(
            id="doc-1",
            language="es",
            fields={"title": "Robótica y drones"},
        )
    ]


async def test_all_generation_can_be_disabled(tmp_path: Path) -> None:
    config = build_config(
        tmp_path,
        languages={"source": "es", "targets": []},
        forms={"paraphrases": 0, "queries": 0, "terms": 0, "answer": 0},
        generation={"concepts": False, "relations": False},
    )
    generator = FakeGenerator()
    result = await Compiler(
        config,
        generator=generator,
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    ).build(one_record())

    assert generator.requests == []
    assert result.counts["forms"] == 0
    assert result.counts["concepts"] == 0
    assert result.counts["relations"] == 0
    assert result.counts["links"] == 0


async def test_zero_form_counts_are_not_selected(tmp_path: Path) -> None:
    config = build_config(
        tmp_path,
        languages={"source": "es", "targets": []},
        forms={"paraphrases": 1, "queries": 0, "terms": 0, "answer": 0},
        generation={"concepts": False, "relations": False},
    )
    result = await Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    ).build(one_record())

    forms = Artifact.open(result.path).forms.all()
    assert forms
    assert {form.type for form in forms} == {FormType.PARAPHRASE}


async def test_disabled_layers_are_searchable_and_served(tmp_path: Path) -> None:
    config = build_config(
        tmp_path,
        languages={"source": "es", "targets": []},
        forms={"paraphrases": 0, "queries": 0, "terms": 0, "answer": 0},
        generation={"concepts": False, "relations": False},
    )
    result = await Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    ).build(one_record())

    assert validate_artifact(result.path).valid

    with Artifact.open(result.path) as artifact:
        client = SearchClient(artifact)
        response = client.search("robotica", mode="exact")
        assert response.hits[0].document_id == "doc-1"
        assert response.index.forms == 0
        assert response.query_terms[0].reason == "exact"

    with TestClient(create_serve_app(root=result.path.parent)) as http:
        forms = http.get("/artifacts/artifact/forms").json()
        assert forms["data"] == []
        documents = http.get("/artifacts/artifact/documents").json()
        assert documents["meta"]["count"] == 1
        bundle = http.get("/artifacts/artifact/documents/doc-1/bundle").json()
        assert bundle["data"]["fields"]
        assert bundle["data"]["forms"] == []
        assert http.get("/artifacts/artifact/export").status_code == 200


async def test_concepts_without_relations_keep_links(tmp_path: Path) -> None:
    config = build_config(
        tmp_path,
        languages={"source": "es", "targets": []},
        forms={"paraphrases": 0, "queries": 0, "terms": 0, "answer": 0},
        generation={"concepts": True, "relations": False},
    )
    result = await Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    ).build(one_record())

    assert result.counts["forms"] == 0
    assert result.counts["concepts"] > 0
    assert result.counts["relations"] == 0
    assert result.counts["links"] > 0


async def test_concepts_and_relations_are_capped(tmp_path: Path) -> None:
    config = build_config(
        tmp_path,
        languages={"source": "es", "targets": []},
        forms={"paraphrases": 0, "queries": 0, "terms": 0, "answer": 0},
        generation={
            "concepts": True,
            "relations": True,
            "max_concepts": 1,
            "max_relations": 0,
        },
    )
    result = await Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    ).build(one_record())

    assert result.counts["concepts"] == 1
    assert result.counts["relations"] == 0


def test_cooccurrence_relations_are_opt_in() -> None:
    mentions = [
        ConceptMention(language="es", field_id="field-1", label="robots"),
        ConceptMention(language="es", field_id="field-1", label="drones"),
    ]

    without = build_graph(
        mentions,
        [],
        model="test",
        config_hash="hash",
        include_cooccurrence=False,
    )
    with_cooccurrence = build_graph(
        mentions,
        [],
        model="test",
        config_hash="hash",
        include_cooccurrence=True,
    )

    assert without.relations == []
    assert len(with_cooccurrence.relations) == 1


def test_candidate_model_only_contains_enabled_fields() -> None:
    model = candidate_model(("paraphrases", "terms", "concepts"))
    assert set(model.model_fields) == {"paraphrases", "terms", "concepts"}
    schema = model.model_json_schema()
    assert set(schema["properties"]) == {"paraphrases", "terms", "concepts"}

    empty = candidate_model(())
    assert empty.model_fields == {}


def test_relations_require_concepts(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="generation.relations"):
        build_config(
            tmp_path,
            generation={"concepts": False, "relations": True},
        )
