"""Deterministic model-service doubles for tests."""

from __future__ import annotations

from dataclasses import dataclass, field

from thesaurus.compiler.schemas import (
    GeneratedCandidates,
    GeneratedConcept,
    GeneratedRelation,
    GenerationRequest,
    TranslationRequest,
)
from thesaurus.config import CompilerConfig
from thesaurus.types import RelationType


@dataclass
class FakeGenerator:
    """Deterministic candidate generator that records requests."""

    requests: list[GenerationRequest] = field(default_factory=list)

    async def generate(self, request: GenerationRequest) -> GeneratedCandidates:
        self.requests.append(request)
        base = request.text
        language = request.language
        return GeneratedCandidates(
            paraphrases=[
                f"alternative one for {base}",
                f"alternative two for {base}",
                f"alternative three for {base}",
                f"alternative four for {base}",
            ],
            queries=[
                f"what is {base}",
                f"find {base}",
                f"{base} details",
                f"where is {base}",
            ],
            terms=[
                f"alpha {language}",
                f"beta {language}",
                f"gamma {language}",
                f"delta {language}",
                f"{base} term",
                f"{base} keyword",
            ],
            answer=f"The answer is {base}",
            concepts=[
                GeneratedConcept(
                    label=f"alpha {language}", definition=f"Alpha concept in {language}"
                ),
                GeneratedConcept(
                    label=f"beta {language}", definition=f"Beta concept in {language}"
                ),
            ],
            relations=[
                GeneratedRelation(
                    source=f"alpha {language}",
                    target=f"beta {language}",
                    type=RelationType.RELATED,
                )
            ],
        )


@dataclass
class FakeTranslator:
    """Language-prefixing translator that records requests."""

    requests: list[TranslationRequest] = field(default_factory=list)
    prefix: str = "EN"

    async def translate(self, request: TranslationRequest) -> dict[str, str]:
        self.requests.append(request)
        return {key: f"{self.prefix} {value}" for key, value in request.texts.items()}


@dataclass
class FakeEmbedder:
    """Deterministic bag-of-characters embedder."""

    calls: list[list[str]] = field(default_factory=list)
    dimensions: int = 16

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dimensions
            lowered = text.casefold()
            for index, character in enumerate(lowered):
                vector[ord(character) % self.dimensions] += 1.0 + (index % 3) / 10
            norm = sum(value * value for value in vector) ** 0.5 or 1.0
            vectors.append([value / norm for value in vector])
        return vectors


def build_config(tmp_path, **overrides):
    """Create a valid compiler config rooted at a temporary directory."""
    data = {
        "input": {"path": str(tmp_path / "corpus.jsonl")},
        "languages": {"source": "es", "targets": ["en"]},
        "models": {"llm": "fake-llm", "embedding": "fake-embedding"},
        "output": {"path": str(tmp_path / "artifact")},
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key].update(value)
        else:
            data[key] = value
    return CompilerConfig.model_validate(data)


async def compile_fixture(
    tmp_path,
    records,
    *,
    generator=None,
    translator=None,
    embedder=None,
    config=None,
):
    """Build an artifact with deterministic services."""
    from thesaurus.compiler import Compiler

    config = config or build_config(tmp_path)
    generator = generator or FakeGenerator()
    translator = translator or FakeTranslator()
    embedder = embedder or FakeEmbedder()
    compiler = Compiler(
        config,
        generator=generator,
        translator=translator,
        embedder=embedder,
    )
    result = await compiler.build(records)
    return result, generator, translator, embedder
