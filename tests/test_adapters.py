from __future__ import annotations

import json
from pathlib import Path

import pytest

from thesaurus.adapters.registry import AdapterRegistry
from thesaurus.config import CompilerConfig
from thesaurus.models import Record


def make_config(path: Path, **input_overrides: object) -> CompilerConfig:
    return CompilerConfig.model_validate(
        {
            "input": {"path": str(path), **input_overrides},
            "languages": {"source": "es", "targets": ["en"]},
            "models": {"llm": "test-llm", "embedding": "test-embedding"},
        }
    )


def read_records(config: CompilerConfig) -> list[Record]:
    adapter = AdapterRegistry().get(config)
    return list(adapter.read(config))


def test_jsonl_flattens_nested_fields_and_reserves_metadata(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(
        json.dumps(
            {
                "id": "doc-1",
                "language": "es",
                "title": "Pabellón 3",
                "address": {"city": "Madrid", "zip": 28001},
                "tags": ["robótica", "drones"],
                "metadata": {"type": "poi"},
                "translations": {"en": {"title": "Pavilion 3"}},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    record = read_records(make_config(corpus))[0]

    assert record.id == "doc-1"
    assert record.language == "es"
    assert record.fields == {
        "title": "Pabellón 3",
        "address.city": "Madrid",
        "tags[0]": "robótica",
        "tags[1]": "drones",
    }
    assert record.metadata == {"address.zip": 28001, "type": "poi"}
    assert record.translations == {"en": {"title": "Pavilion 3"}}


def test_json_array_is_multiple_documents(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.json"
    corpus.write_text(
        json.dumps([{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]),
        encoding="utf-8",
    )

    records = read_records(make_config(corpus))

    assert [record.id for record in records] == ["a", "b"]
    assert [record.fields for record in records] == [{"title": "A"}, {"title": "B"}]


def test_array_join_mode(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(
        json.dumps({"id": "doc-1", "tags": ["robótica", "drones"]}) + "\n",
        encoding="utf-8",
    )

    record = read_records(make_config(corpus, array_mode="join"))[0]

    assert record.fields == {"tags": "robótica drones"}


def test_field_paths_restrict_ingestion(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(
        json.dumps(
            {
                "id": "doc-1",
                "title": "T",
                "body": "B",
                "address": {"city": "C", "zip": 1},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    record = read_records(make_config(corpus, field_paths=["title", "address.city"]))[0]

    assert record.fields == {"title": "T", "address.city": "C"}


def test_exclude_paths_drops_subtrees(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(
        json.dumps({"id": "doc-1", "title": "T", "internal": {"note": "x"}}) + "\n",
        encoding="utf-8",
    )

    record = read_records(make_config(corpus, exclude_paths=["internal"]))[0]

    assert record.fields == {"title": "T"}


def test_missing_id_is_content_addressed(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(json.dumps({"title": "Sin id"}) + "\n", encoding="utf-8")

    record = read_records(make_config(corpus))[0]

    assert record.id.startswith("doc-")
    assert len(record.id) == 16


def test_csv_reads_translation_columns(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text(
        "id,language,title,title__en,description\n"
        "doc-1,es,Pabellón 3,Pavilion 3,Expositores de robótica\n",
        encoding="utf-8",
    )

    record = read_records(make_config(corpus, format="csv"))[0]

    assert record.id == "doc-1"
    assert record.language == "es"
    assert record.fields == {
        "title": "Pabellón 3",
        "description": "Expositores de robótica",
    }
    assert record.translations == {"en": {"title": "Pavilion 3"}}


def test_csv_metadata_paths(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.csv"
    corpus.write_text(
        "id,language,title,type,internal\n"
        "doc-1,es,Título,poi,secret\n",
        encoding="utf-8",
    )

    record = read_records(make_config(corpus, format="csv", metadata_paths=["type"]))[0]

    assert record.fields == {"title": "Título", "internal": "secret"}
    assert record.metadata == {"type": "poi"}


def test_adapter_requires_an_input_path() -> None:
    config = CompilerConfig.model_validate(
        {
            "input": {},
            "languages": {"source": "es"},
            "models": {"llm": "test", "embedding": "test"},
        }
    )
    with pytest.raises(ValueError, match="input.path"):
        AdapterRegistry().get(config)


def test_source_is_kept_only_when_requested(tmp_path: Path) -> None:
    corpus = tmp_path / "corpus.jsonl"
    corpus.write_text(json.dumps({"id": "doc-1", "title": "T"}) + "\n", encoding="utf-8")

    assert read_records(make_config(corpus))[0].source is None
    assert read_records(make_config(corpus, keep_source=True))[0].source == {
        "id": "doc-1",
        "title": "T",
    }
