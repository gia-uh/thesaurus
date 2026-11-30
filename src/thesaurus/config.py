"""Execution configuration.

The configuration describes how to run the compiler. Semantic layers such as
concepts, relations, and views are artifact data, not configuration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from thesaurus.types import (
    ArrayMode,
    ContextMode,
    FormType,
    InputFormat,
    ThresholdMode,
    TranslationStrategy,
)


class CsvOptions(BaseModel):
    """CSV-specific ingestion options."""

    delimiter: str = ","
    translation_suffix: str = "__{lang}"


class InputConfig(BaseModel):
    """How to read a corpus and map it to canonical records."""

    path: Path | None = None
    format: InputFormat = InputFormat.AUTO
    encoding: str = "utf-8"
    id_path: str = "id"
    language_path: str | None = "language"
    translations_path: str | None = "translations"
    metadata_paths: list[str] = Field(default_factory=list)
    field_paths: list[str] = Field(default_factory=list)
    exclude_paths: list[str] = Field(default_factory=list)
    array_mode: ArrayMode = ArrayMode.INDEX
    keep_source: bool = False
    csv: CsvOptions = Field(default_factory=CsvOptions)


class LanguagesConfig(BaseModel):
    """Source and target languages."""

    source: str
    targets: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _source_is_not_a_target(self) -> LanguagesConfig:
        if self.source in self.targets:
            raise ValueError("source language must not appear in target languages")
        return self


class ModelsConfig(BaseModel):
    """OpenAI-compatible model endpoints."""

    llm: str
    embedding: str
    base_url: str | None = None
    api_key_env: str = "API_KEY"
    embedding_batch_tokens: int = Field(default=8000, gt=0)


class ContextConfig(BaseModel):
    """Context passed to the generator for each field."""

    mode: ContextMode = ContextMode.AUTO
    max_tokens: int = Field(default=4096, gt=0)
    include_field_id: bool = True


class FormsConfig(BaseModel):
    """Number of forms to keep for each type. Zero disables the type."""

    paraphrases: int = Field(default=3, ge=0)
    queries: int = Field(default=3, ge=0)
    terms: int = Field(default=5, ge=0)
    answer: int = Field(default=1, ge=0)

    def count(self, form_type: FormType) -> int:
        return {
            FormType.PARAPHRASE: self.paraphrases,
            FormType.QUERY: self.queries,
            FormType.TERM: self.terms,
            FormType.ANSWER: self.answer,
        }[form_type]


class GenerationConfig(BaseModel):
    """Candidate generation parameters."""

    candidate_multiplier: int = Field(default=3, ge=1)
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_concurrency: int = Field(default=4, ge=1)
    retries: int = Field(default=2, ge=0)
    max_field_chars: int = Field(default=8000, gt=0)
    max_form_chars: int = Field(default=500, gt=0)
    concepts: bool = True
    relations: bool = True
    max_concepts: int = Field(default=3, ge=0)
    max_relations: int = Field(default=3, ge=0)
    cooccurrence: bool = False

    @model_validator(mode="after")
    def _relations_require_concepts(self) -> GenerationConfig:
        if self.relations and not self.concepts:
            raise ValueError("generation.relations requires generation.concepts")
        return self


class ThresholdConfig(BaseModel):
    """Minimum semantic similarity for a form type.

    ``relative`` uses a percentile of the candidate score distribution.
    ``absolute`` uses ``absolute`` directly.
    ``adaptive`` starts at ``absolute`` and descends by ``step`` until
    ``floor`` when too few candidates survive.
    """

    mode: ThresholdMode = ThresholdMode.RELATIVE
    percentile: float = Field(default=0.5, ge=0.0, le=1.0)
    absolute: float = Field(default=0.80, ge=-1.0, le=1.0)
    floor: float = Field(default=0.60, ge=-1.0, le=1.0)
    step: float = Field(default=0.05, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _floor_is_below_absolute(self) -> ThresholdConfig:
        if self.mode == ThresholdMode.ADAPTIVE and self.floor > self.absolute:
            raise ValueError("floor must be less than or equal to absolute")
        return self


class ThresholdsConfig(BaseModel):
    """Per-form thresholds.

    Terms and answers are not selected by cosine similarity. A ``None`` value
    means the form type uses its own selection rule.
    """

    paraphrases: ThresholdConfig = Field(
        default_factory=lambda: ThresholdConfig(absolute=0.85)
    )
    queries: ThresholdConfig = Field(
        default_factory=lambda: ThresholdConfig(absolute=0.75)
    )
    terms: ThresholdConfig | None = None
    answer: ThresholdConfig | None = None


class SelectionConfig(BaseModel):
    """How candidates become forms."""

    strategy: Literal["pareto"] = "pareto"
    diversity: Literal["between_candidates"] = "between_candidates"
    thresholds: ThresholdsConfig = Field(default_factory=ThresholdsConfig)


class TranslationConfig(BaseModel):
    """How target-language fields are produced."""

    strategy: TranslationStrategy = TranslationStrategy.TRANSLATE_SOURCE
    glossary: Path | None = None
    preserve: list[str] = Field(default_factory=list)


class OutputConfig(BaseModel):
    """Where and how the artifact is written."""

    path: Path = Path("artifact")
    artifact_id: str | None = None
    layout: Literal["layered"] = "layered"
    compression: Literal["none"] = "none"
    overwrite: bool = False


class CacheConfig(BaseModel):
    """Incremental build cache.

    The cache is a content-addressed sidecar next to the artifact. It never
    becomes part of the artifact contract.
    """

    enabled: bool = True
    path: Path | None = None


class CompilerConfig(BaseModel):
    """Root execution configuration."""

    version: Literal[1] = 1
    input: InputConfig
    languages: LanguagesConfig
    models: ModelsConfig
    context: ContextConfig = Field(default_factory=ContextConfig)
    forms: FormsConfig = Field(default_factory=FormsConfig)
    generation: GenerationConfig = Field(default_factory=GenerationConfig)
    selection: SelectionConfig = Field(default_factory=SelectionConfig)
    translation: TranslationConfig = Field(default_factory=TranslationConfig)
    output: OutputConfig = Field(default_factory=OutputConfig)
    cache: CacheConfig = Field(default_factory=CacheConfig)
    seed: int = 42


def load_config(path: str | Path) -> CompilerConfig:
    """Load a YAML configuration file and resolve relative paths."""
    config_path = Path(path).resolve()
    data = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("configuration root must be a mapping")

    config = CompilerConfig.model_validate(data)
    if config.input.path and not config.input.path.is_absolute():
        config.input.path = config_path.parent / config.input.path
    if not config.output.path.is_absolute():
        config.output.path = config_path.parent / config.output.path
    if config.cache.path and not config.cache.path.is_absolute():
        config.cache.path = config_path.parent / config.cache.path
    if config.translation.glossary and not config.translation.glossary.is_absolute():
        config.translation.glossary = config_path.parent / config.translation.glossary
    return config
