from __future__ import annotations

from pathlib import Path

import pytest

from tests.fakes import (
    FakeEmbedder,
    FakeGenerator,
    FakeTranslator,
    build_config,
    compile_fixture,
)
from thesaurus.artifact import Artifact
from thesaurus.compiler.context import ContextBuilder
from thesaurus.compiler.select import (
    cosine,
    pareto_front,
    quantile,
    resolve_threshold,
    select_diverse,
)
from thesaurus.config import CompilerConfig, ThresholdConfig
from thesaurus.models import Record
from thesaurus.types import Status, TranslationStrategy


def records() -> list[Record]:
    return [
        Record(
            id="doc-1",
            language="es",
            fields={
                "title": "Pabellón de robótica",
                "description": "Expositores de robots y drones",
            },
        ),
        Record(
            id="doc-2",
            language="es",
            fields={
                "title": "Pabellón de energía",
                "description": "Paneles solares y almacenamiento",
            },
        ),
    ]


async def test_build_writes_layered_artifact(tmp_path: Path) -> None:
    result, generator, translator, embedder = await compile_fixture(
        tmp_path, records()
    )

    assert result.artifact_id == "artifact"
    assert result.path == tmp_path / "artifact"
    assert result.counts["documents"] == 2
    assert result.counts["fields"] == 4
    assert result.counts["forms"] > 0
    assert result.counts["concepts"] > 0
    assert result.counts["views"] == 4
    assert result.warnings == []
    assert len(generator.requests) == 8  # four fields, two languages
    assert len(translator.requests) == 4  # one per field
    assert embedder.calls

    for name in (
        "manifest.json",
        "documents.jsonl",
        "fields.jsonl",
        "forms.jsonl",
        "concepts.jsonl",
        "relations.jsonl",
        "links.jsonl",
        "views.json",
        "audit.jsonl",
    ):
        assert (result.path / name).is_file(), name

    artifact = Artifact.open(result.path)
    assert artifact.manifest.counts == result.counts
    assert {form.language for form in artifact.forms.all()} == {"es", "en"}
    assert {view.id for view in artifact.views.all()} == {
        "default",
        "approved",
        "lang-en",
        "lang-es",
    }
    assert all(form.status == Status.PROPOSED for form in artifact.forms.all())
    assert all(
        field.translations["en"].provenance.method == "llm"
        for field in artifact.fields.all()
    )
    assert artifact.links.filter(source_type="field")
    assert artifact.links.filter(source_type="form")

    bundle = artifact.bundle("doc-1")
    assert bundle is not None
    assert bundle.document.id == "doc-1"
    assert len(bundle.fields) == 2
    assert bundle.forms
    assert bundle.concepts


async def test_translate_candidates_generates_only_in_source(tmp_path: Path) -> None:
    config = build_config(
        tmp_path, translation={"strategy": "translate_candidates"}
    )
    result, generator, translator, _ = await compile_fixture(
        tmp_path, records(), config=config
    )

    assert len(generator.requests) == 4  # source fields only
    translated_keys = {
        key for request in translator.requests for key in request.texts
    }
    assert any(key.startswith("p") for key in translated_keys)
    assert any(key.startswith("q") for key in translated_keys)
    assert any(key.startswith("t") for key in translated_keys)

    artifact = Artifact.open(result.path)
    assert {form.language for form in artifact.forms.all()} == {"es", "en"}
    assert all(not field.translations for field in artifact.fields.all())
    english = artifact.forms.filter(language="en")
    assert english
    assert all(form.provenance.translated_from == "es" for form in english)


async def test_select_then_translate_keeps_evidence(tmp_path: Path) -> None:
    config = build_config(
        tmp_path, translation={"strategy": "select_then_translate"}
    )
    result, generator, translator, _ = await compile_fixture(
        tmp_path, records(), config=config
    )

    assert len(generator.requests) == 4
    artifact = Artifact.open(result.path)
    english = artifact.forms.filter(language="en")
    assert english
    assert all(form.evidence for form in english)
    assert all(form.provenance.translated_from == "es" for form in english)
    assert translator.requests


async def test_provided_translation_is_reused(tmp_path: Path) -> None:
    provided = [
        Record(
            id="doc-1",
            language="es",
            fields={"title": "Pabellón de robótica"},
            translations={"en": {"title": "Robotics pavilion"}},
        )
    ]
    config = build_config(tmp_path)
    result, generator, translator, _ = await compile_fixture(
        tmp_path, provided, config=config
    )

    title_requests = [
        request
        for request in translator.requests
        if "Pabellón de robótica" in request.texts.values()
    ]
    assert title_requests == []
    english_texts = {
        request.text
        for request in generator.requests
        if request.language == "en"
    }
    assert any("Robotics pavilion" in text for text in english_texts)

    artifact = Artifact.open(result.path)
    title_field = next(field for field in artifact.fields.all() if field.path == "title")
    assert title_field.translations["en"].provenance.method == "provided"


async def test_empty_corpus_and_duplicate_ids_fail(tmp_path: Path) -> None:
    from thesaurus.compiler import Compiler

    config = build_config(tmp_path)
    compiler = Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    )
    with pytest.raises(ValueError, match="no records"):
        await compiler.build([])
    with pytest.raises(ValueError, match="duplicate"):
        await compiler.build([records()[0], records()[0]])


def test_threshold_modes() -> None:
    values = [0.1, 0.4, 0.8, 0.9]

    assert quantile(values, 0.5) == pytest.approx(0.6)
    assert resolve_threshold(values, None, 2) is None

    config = CompilerConfig.model_validate(
        {
            "input": {"path": "corpus.jsonl"},
            "languages": {"source": "es", "targets": ["en"]},
            "models": {"llm": "x", "embedding": "x"},
        }
    )
    relative = config.selection.thresholds.paraphrases
    assert resolve_threshold(values, relative, 2) == pytest.approx(0.6)

    adaptive = relative.model_copy(
        update={"mode": "adaptive", "absolute": 0.95, "floor": 0.5, "step": 0.1}
    )
    assert resolve_threshold(values, adaptive, 3) == pytest.approx(0.5)
    wider = adaptive.model_copy(update={"floor": 0.3})
    assert resolve_threshold(values, wider, 3) == pytest.approx(0.35)
    absolute = relative.model_copy(update={"mode": "absolute", "absolute": 0.5})
    assert resolve_threshold(values, absolute, 2) == pytest.approx(0.5)


def test_pareto_and_diversity() -> None:
    similarities = [0.9, 0.8, 0.7, 0.1]
    vectors = [
        [1.0, 0.0],
        [0.99, 0.01],
        [0.0, 1.0],
        [0.0, -1.0],
    ]

    front = pareto_front([0.9, 0.8], [[1.0, 0.0], [1.0, 0.0]], [0, 1])
    assert front == [0]  # the second point is dominated on both axes

    picks, threshold = select_diverse(
        similarities,
        vectors,
        ThresholdConfig(mode="absolute", absolute=0.0),
        2,
    )
    assert threshold is not None
    assert len(picks) == 2
    assert len({pick.index for pick in picks}) == 2
    assert cosine(vectors[0], vectors[0]) == pytest.approx(1.0)


def test_context_modes(tmp_path: Path) -> None:
    record = records()[0]
    field_mode = build_config(tmp_path, context={"mode": "field"})
    assert ContextBuilder(field_mode).build(record, "title", record.fields["title"]) == ""

    document_mode = build_config(tmp_path, context={"mode": "document"})
    context = ContextBuilder(document_mode).build(record, "title", record.fields["title"])
    assert "description: Expositores" in context
    assert "title:" not in context

    auto_mode = build_config(
        tmp_path, context={"mode": "auto", "max_tokens": 15}
    )
    context = ContextBuilder(auto_mode).build(record, "title", record.fields["title"])
    assert "Summary:" in context
    assert "Field id: title" in context


def test_translation_strategy_default_is_translate_source(tmp_path: Path) -> None:
    config = build_config(tmp_path)
    assert config.translation.strategy == TranslationStrategy.TRANSLATE_SOURCE
