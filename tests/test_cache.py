from __future__ import annotations

from pathlib import Path

from tests.fakes import (
    FakeEmbedder,
    FakeGenerator,
    FakeTranslator,
    build_config,
)
from thesaurus.artifact import Artifact
from thesaurus.compiler import Compiler
from thesaurus.models import Record


def records() -> list[Record]:
    return [
        Record(
            id="doc-1",
            language="es",
            fields={
                "title": "Pabellón de robótica",
                "description": "Robots y drones para exteriores",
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


def make_compiler(config, generator=None, translator=None, embedder=None):
    return Compiler(
        config,
        generator=generator or FakeGenerator(),
        translator=translator or FakeTranslator(),
        embedder=embedder or FakeEmbedder(),
    )


async def test_second_build_is_fully_cached(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    config = build_config(
        tmp_path,
        output={"path": str(tmp_path / "artifact-one"), "artifact_id": "one"},
        cache={"enabled": True, "path": str(cache_dir)},
    )
    first_generator = FakeGenerator()
    first_translator = FakeTranslator()
    first_embedder = FakeEmbedder()
    first = await make_compiler(
        config, first_generator, first_translator, first_embedder
    ).build(records())

    assert first.cache is not None
    assert first.cache.misses > 0
    assert first.cache.writes > 0
    assert first_generator.requests
    assert first_translator.requests
    assert first_embedder.calls

    second_config = config.model_copy(deep=True)
    second_config.output.path = tmp_path / "artifact-two"
    second_config.output.artifact_id = "two"
    second_generator = FakeGenerator()
    second_translator = FakeTranslator()
    second_embedder = FakeEmbedder()
    second = await make_compiler(
        second_config, second_generator, second_translator, second_embedder
    ).build(records())

    assert second.cache is not None
    assert second.cache.misses == 0
    assert second.cache.hits > 0
    assert second_generator.requests == []
    assert second_translator.requests == []
    assert second_embedder.calls == []

    first_artifact = Artifact.open(first.path)
    second_artifact = Artifact.open(second.path)
    assert _forms(first_artifact) == _forms(second_artifact)
    assert [
        (concept.id, concept.labels)
        for concept in sorted(first_artifact.concepts.all(), key=lambda item: item.id)
    ] == [
        (concept.id, concept.labels)
        for concept in sorted(second_artifact.concepts.all(), key=lambda item: item.id)
    ]


async def test_cache_is_invalidated_only_for_changed_fields(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    config = build_config(
        tmp_path,
        context={"mode": "field"},
        output={"path": str(tmp_path / "artifact-one"), "artifact_id": "one"},
        cache={"enabled": True, "path": str(cache_dir)},
    )
    await make_compiler(config).build(records())

    changed = records()
    changed[0].fields["title"] = "Pabellón de inteligencia artificial"
    second_config = config.model_copy(deep=True)
    second_config.output.path = tmp_path / "artifact-two"
    second_config.output.artifact_id = "two"
    generator = FakeGenerator()
    translator = FakeTranslator()
    await make_compiler(second_config, generator, translator).build(changed)

    assert generator.requests
    assert {request.field_path for request in generator.requests} == {"title"}


async def test_cache_can_be_disabled(tmp_path: Path) -> None:
    config = build_config(
        tmp_path,
        output={"path": str(tmp_path / "artifact-one"), "artifact_id": "one"},
        cache={"enabled": False},
    )
    first_generator = FakeGenerator()
    first = await make_compiler(config, first_generator).build(records())
    assert first.cache is None

    second_config = config.model_copy(deep=True)
    second_config.output.path = tmp_path / "artifact-two"
    second_config.output.artifact_id = "two"
    second_generator = FakeGenerator()
    second = await make_compiler(second_config, second_generator).build(records())

    assert second.cache is None
    assert first_generator.requests
    assert second_generator.requests


async def test_corrupt_cache_entry_is_rebuilt(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    config = build_config(
        tmp_path,
        output={"path": str(tmp_path / "artifact-one"), "artifact_id": "one"},
        cache={"enabled": True, "path": str(cache_dir)},
    )
    await make_compiler(config).build(records())

    entry = next((cache_dir / "generations").rglob("*.json"))
    entry.write_text("{broken", encoding="utf-8")

    second_config = config.model_copy(deep=True)
    second_config.output.path = tmp_path / "artifact-two"
    second_config.output.artifact_id = "two"
    generator = FakeGenerator()
    second = await make_compiler(second_config, generator).build(records())

    assert second.cache is not None
    assert second.cache.errors == 0
    assert second.cache.misses >= 1
    assert generator.requests


async def test_cached_build_does_not_construct_model_clients(
    tmp_path: Path, monkeypatch
) -> None:
    import thesaurus.compiler.core as compiler_core

    cache_dir = tmp_path / "cache"
    config = build_config(
        tmp_path,
        output={"path": str(tmp_path / "artifact-one"), "artifact_id": "one"},
        cache={"enabled": True, "path": str(cache_dir)},
    )
    await make_compiler(config).build(records())

    def fail(_config):
        raise AssertionError("a cached build must not construct model clients")

    monkeypatch.setattr(compiler_core, "LingoGenerator", fail)
    monkeypatch.setattr(compiler_core, "LingoTranslator", fail)
    monkeypatch.setattr(compiler_core, "LingoEmbedder", fail)

    second_config = config.model_copy(deep=True)
    second_config.output.path = tmp_path / "artifact-two"
    second_config.output.artifact_id = "two"
    second = await Compiler(second_config).build(records())

    assert second.cache is not None
    assert second.cache.misses == 0
    assert second.cache.hits > 0


def _forms(artifact: Artifact) -> list[tuple[str, str, str, str]]:
    return sorted(
        (form.id, form.type, form.text, form.language)
        for form in artifact.forms.all()
    )
