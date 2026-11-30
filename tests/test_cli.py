from __future__ import annotations

import json
from pathlib import Path

import pytest

import thesaurus.compiler as compiler_module
from tests.fakes import FakeEmbedder, FakeGenerator, FakeTranslator
from thesaurus.cli import main
from thesaurus.compiler import Compiler as RealCompiler

CONFIG = """
input:
  path: corpus.jsonl
  format: jsonl
languages:
  source: es
  targets: [en]
models:
  llm: fake-llm
  embedding: fake-embedding
output:
  path: artifact
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "config.yaml").write_text(CONFIG, encoding="utf-8")
    (tmp_path / "corpus.jsonl").write_text(
        '{"id": "doc-1", "language": "es", "title": "Pabellón de robótica"}\n',
        encoding="utf-8",
    )
    return tmp_path


def test_cli_inspect(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["inspect", "--config", str(project / "config.yaml"), "--limit", "1"]) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["id"] == "doc-1"


def test_cli_build(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def factory(config):
        return RealCompiler(
            config,
            generator=FakeGenerator(),
            translator=FakeTranslator(),
            embedder=FakeEmbedder(),
        )

    monkeypatch.setattr(compiler_module, "Compiler", factory)
    code = main(["build", "--config", str(project / "config.yaml"), "--quiet"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["artifact_id"] == "artifact"
    assert payload["counts"]["documents"] == 1
    assert (project / "artifact" / "manifest.json").is_file()


def test_cli_build_generation_flags(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    captured = []

    def factory(config):
        captured.append(config)
        return RealCompiler(
            config,
            generator=FakeGenerator(),
            translator=FakeTranslator(),
            embedder=FakeEmbedder(),
        )

    monkeypatch.setattr(compiler_module, "Compiler", factory)
    code = main(
        [
            "build",
            "--config",
            str(project / "config.yaml"),
            "--forms-paraphrases",
            "0",
            "--forms-queries",
            "1",
            "--forms-terms",
            "0",
            "--forms-answer",
            "0",
            "--no-concepts",
            "--quiet",
        ]
    )
    assert code == 0
    _ = capsys.readouterr()
    config = captured[0]
    assert config.forms.paraphrases == 0
    assert config.forms.queries == 1
    assert config.forms.terms == 0
    assert config.forms.answer == 0
    assert config.generation.concepts is False
    assert config.generation.relations is False


def test_cli_rejects_relations_without_concepts(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def factory(config):
        return RealCompiler(
            config,
            generator=FakeGenerator(),
            translator=FakeTranslator(),
            embedder=FakeEmbedder(),
        )

    monkeypatch.setattr(compiler_module, "Compiler", factory)
    code = main(
        [
            "build",
            "--config",
            str(project / "config.yaml"),
            "--no-concepts",
            "--relations",
        ]
    )
    assert code == 1
    assert "relations require concepts" in capsys.readouterr().err


def test_cli_build_cache_flags(
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def factory(config):
        return RealCompiler(
            config,
            generator=FakeGenerator(),
            translator=FakeTranslator(),
            embedder=FakeEmbedder(),
        )

    monkeypatch.setattr(compiler_module, "Compiler", factory)
    cache = project / "cache"
    config = str(project / "config.yaml")

    assert main(["build", "--config", config, "--cache-dir", str(cache), "--quiet"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["cache"]["misses"] > 0

    assert (
        main(
            [
                "build",
                "--config",
                config,
                "--cache-dir",
                str(cache),
                "--overwrite",
                "--quiet",
            ]
        )
        == 0
    )
    second = json.loads(capsys.readouterr().out)
    assert second["cache"]["hits"] > 0
    assert second["cache"]["misses"] == 0

    assert main(["build", "--config", config, "--no-cache", "--overwrite", "--quiet"]) == 0
    disabled = json.loads(capsys.readouterr().out)
    assert disabled["cache"] is None


def test_cli_build_reports_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "missing.yaml"
    assert main(["build", "--config", str(missing), "--quiet"]) == 1
    assert "error:" in capsys.readouterr().err


def test_cli_artifact_api_requires_mount(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["artifact-api"]) == 1
    assert "provide --scan" in capsys.readouterr().err
