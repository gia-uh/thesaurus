from __future__ import annotations

from pathlib import Path

import pytest

from thesaurus.config import CompilerConfig, load_config
from thesaurus.types import ContextMode, ThresholdMode, TranslationStrategy


def test_defaults() -> None:
    config = CompilerConfig.model_validate(
        {
            "input": {"path": "corpus.jsonl"},
            "languages": {"source": "es", "targets": ["en"]},
            "models": {"llm": "test-llm", "embedding": "test-embedding"},
        }
    )

    assert config.context.mode == ContextMode.AUTO
    assert config.translation.strategy == TranslationStrategy.TRANSLATE_SOURCE
    assert config.selection.thresholds.paraphrases.mode == ThresholdMode.RELATIVE
    assert config.selection.thresholds.paraphrases.absolute == 0.85
    assert config.selection.thresholds.queries.absolute == 0.75
    assert config.forms.paraphrases == 3
    assert config.generation.candidate_multiplier == 3
    assert config.seed == 42


def test_source_language_cannot_be_a_target() -> None:
    with pytest.raises(ValueError, match="source language"):
        CompilerConfig.model_validate(
            {
                "input": {"path": "corpus.jsonl"},
                "languages": {"source": "es", "targets": ["es"]},
                "models": {"llm": "test", "embedding": "test"},
            }
        )


def test_adaptive_threshold_requires_floor_below_absolute() -> None:
    with pytest.raises(ValueError, match="floor"):
        CompilerConfig.model_validate(
            {
                "input": {"path": "corpus.jsonl"},
                "languages": {"source": "es", "targets": ["en"]},
                "models": {"llm": "test", "embedding": "test"},
                "selection": {
                    "thresholds": {
                        "paraphrases": {
                            "mode": "adaptive",
                            "absolute": 0.50,
                            "floor": 0.60,
                        }
                    }
                },
            }
        )


def test_load_config_resolves_relative_paths(tmp_path: Path) -> None:
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        """
input:
  path: corpus.jsonl
languages:
  source: es
  targets: [en]
models:
  llm: test
  embedding: test
output:
  path: artifact
""",
        encoding="utf-8",
    )

    config = load_config(config_file)

    assert config.input.path == tmp_path / "corpus.jsonl"
    assert config.output.path == tmp_path / "artifact"
