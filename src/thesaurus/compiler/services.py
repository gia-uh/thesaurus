"""Construction-time model services: generation, translation, and embeddings."""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Protocol

from lingo import LLM, Embedder, Message

from thesaurus.compiler.schemas import (
    GeneratedCandidates,
    GeneratedConcept,
    GeneratedRelation,
    GenerationRequest,
    TranslationBatch,
    TranslationRequest,
    candidate_model,
)
from thesaurus.config import CompilerConfig

GENERATOR_PROMPT_VERSION = 3
TRANSLATOR_PROMPT_VERSION = 1

GENERATOR_SYSTEM = """\
You build lexical search indexes for a multilingual catalog.
For one field of one document, produce concise retrieval forms that a search
engine could match against. Stay faithful to the given text. Never invent
facts, prices, dates, or names. Write all output in the requested language.
Terms must be lowercase noun phrases. Queries must read like real user
searches. Answers must be short and directly supported by the text. Concepts
must be domain-specific, never generic words, document types, actions, or
adjectives. Add a relation only when the text supports it; use related only as
a last resort.
"""

TRANSLATOR_SYSTEM = """\
You translate catalog content for a multilingual lexical search index.
Translate faithfully and keep named entities, codes, and numbers unchanged.
Use the glossary when provided. Return every requested key exactly once.
"""


class Generator(Protocol):
    """Produces candidates for one field and language."""

    async def generate(self, request: GenerationRequest) -> GeneratedCandidates: ...


class Translator(Protocol):
    """Translates a batch of strings into one language."""

    async def translate(self, request: TranslationRequest) -> dict[str, str]: ...


class EmbeddingProvider(Protocol):
    """Embeds texts for similarity scoring."""

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class LazyGenerator:
    """Construct the real generator only when a cache miss needs it."""

    def __init__(self, factory: Callable[[], Generator]) -> None:
        self._factory = factory
        self._inner: Generator | None = None

    async def generate(self, request: GenerationRequest) -> GeneratedCandidates:
        if self._inner is None:
            self._inner = self._factory()
        return await self._inner.generate(request)


class LazyTranslator:
    """Construct the real translator only when a cache miss needs it."""

    def __init__(self, factory: Callable[[], Translator]) -> None:
        self._factory = factory
        self._inner: Translator | None = None

    async def translate(self, request: TranslationRequest) -> dict[str, str]:
        if self._inner is None:
            self._inner = self._factory()
        return await self._inner.translate(request)


class LazyEmbedder:
    """Construct the real embedding provider only on a cache miss."""

    def __init__(self, factory: Callable[[], EmbeddingProvider]) -> None:
        self._factory = factory
        self._inner: EmbeddingProvider | None = None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if self._inner is None:
            self._inner = self._factory()
        return await self._inner.embed(texts)


class LingoGenerator:
    """Generator backed by a lingo LLM with structured output."""

    def __init__(self, config: CompilerConfig) -> None:
        self._config = config
        self._llm = LLM(
            model=config.models.llm,
            base_url=config.models.base_url,
            api_key=os.getenv(config.models.api_key_env),
            create_attempts=config.generation.retries + 1,
        )

    async def generate(self, request: GenerationRequest) -> GeneratedCandidates:
        counts = request.counts
        enabled: list[str] = []
        if counts.get("paraphrase", 0) > 0:
            enabled.append("paraphrases")
        if counts.get("query", 0) > 0:
            enabled.append("queries")
        if counts.get("term", 0) > 0:
            enabled.append("terms")
        if counts.get("answer", 0) > 0:
            enabled.append("answer")
        if request.include_concepts:
            enabled.append("concepts")
            if request.include_relations:
                enabled.append("relations")
        if not enabled:
            return GeneratedCandidates()

        prompt = [
            f"Language: {request.language}",
            f"Field: {request.field_path}",
            f"Field id: {request.field_id}" if self._config.context.include_field_id else "",
            "",
            "Field text:",
            request.text,
        ]
        if request.context:
            prompt.extend(["", "Document context:", request.context])
        if request.metadata:
            prompt.extend(["", f"Metadata: {request.metadata}"])
        requested: list[str] = [""]
        requested.append("Return only these fields:")
        if "paraphrases" in enabled:
            requested.append(f"- paraphrases: up to {counts.get('paraphrase', 0)}")
        if "queries" in enabled:
            requested.append(f"- queries: up to {counts.get('query', 0)}")
        if "terms" in enabled:
            requested.append(f"- terms: up to {counts.get('term', 0)}")
        if "answer" in enabled:
            requested.append("- answer: one short answer")
        if "concepts" in enabled:
            requested.append(
                f"- concepts: up to {request.max_concepts} domain-specific "
                "concepts mentioned in the field; no generic words"
            )
        if "relations" in enabled:
            requested.append(
                f"- relations: up to {request.max_relations} typed relations "
                "between those concepts, only when supported by the text "
                "(equivalent, paraphrase, abbreviation, broader, narrower, related)"
            )
        requested.extend(
            [
                "",
                f"Keep every generated text under {request.max_chars} characters.",
            ]
        )
        prompt.extend(requested)
        messages = [
            Message.system(GENERATOR_SYSTEM),
            Message.user("\n".join(line for line in prompt if line != "")),
        ]
        result = await self._llm.create(
            candidate_model(tuple(enabled)),
            messages,
            temperature=self._config.generation.temperature,
        )
        return _clean(
            GeneratedCandidates(**result.model_dump()),
            request.max_chars,
        )


class LingoTranslator:
    """Translator backed by a lingo LLM with structured output."""

    def __init__(self, config: CompilerConfig) -> None:
        self._config = config
        self._llm = LLM(
            model=config.models.llm,
            base_url=config.models.base_url,
            api_key=os.getenv(config.models.api_key_env),
            create_attempts=config.generation.retries + 1,
        )

    async def translate(self, request: TranslationRequest) -> dict[str, str]:
        if not request.texts:
            return {}
        lines = [
            f"Source language: {request.source_language}",
            f"Target language: {request.target_language}",
        ]
        if request.context:
            lines.extend(["", "Document context:", request.context])
        if request.glossary:
            lines.extend(["", "Glossary:"])
            lines.extend(
                f"- {source} => {target}"
                for source, target in sorted(request.glossary.items())
            )
        if request.preserve:
            lines.extend(["", "Do not translate these terms: " + ", ".join(request.preserve)])
        lines.append("")
        lines.append("Translate each item:")
        for key, text in request.texts.items():
            lines.append(f"[{key}] {text}")
        messages = [
            Message.system(TRANSLATOR_SYSTEM),
            Message.user("\n".join(lines)),
        ]
        batch = await self._llm.create(
            TranslationBatch,
            messages,
            temperature=0,
        )
        translated: dict[str, str] = {}
        by_source = {
            source: key for key, source in request.texts.items() if source
        }
        for item in batch.items:
            text = item.text.strip()
            if not text:
                continue
            key = item.key if item.key in request.texts else by_source.get(item.key)
            if key is not None and key not in translated:
                translated[key] = text

        missing = set(request.texts) - set(translated)
        # Small models sometimes echo the source text as the key. If the
        # cardinality matches, preserve order as a final fallback.
        if missing and len(batch.items) == len(request.texts):
            for key, item in zip(request.texts, batch.items, strict=True):
                text = item.text.strip()
                if key in missing and text:
                    translated[key] = text

        missing = set(request.texts) - set(translated)
        if missing:
            raise ValueError(f"translation omitted keys: {sorted(missing)}")
        return translated


class LingoEmbedder:
    """Embedding provider backed by lingo's OpenAI-compatible embedder."""

    def __init__(self, config: CompilerConfig) -> None:
        self._embedder = Embedder(
            model=config.models.embedding,
            base_url=config.models.base_url,
            api_key=os.getenv(config.models.api_key_env),
            max_tokens_per_batch=config.models.embedding_batch_tokens,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = await self._embedder.embed(texts)
        return list(vectors)


def _clean(candidates: GeneratedCandidates, max_chars: int) -> GeneratedCandidates:
    def texts(values: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned: list[str] = []
        for value in values:
            text = " ".join(value.split())[:max_chars]
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                cleaned.append(text)
        return cleaned

    answer = " ".join(candidates.answer.split())[:max_chars] if candidates.answer else None
    concepts = [
        GeneratedConcept(
            label=" ".join(concept.label.split())[:max_chars],
            definition=(
                " ".join(concept.definition.split())[:max_chars]
                if concept.definition
                else None
            ),
        )
        for concept in candidates.concepts
        if concept.label.strip()
    ]
    relations = [
        GeneratedRelation(
            source=" ".join(relation.source.split())[:max_chars],
            target=" ".join(relation.target.split())[:max_chars],
            type=relation.type,
        )
        for relation in candidates.relations
        if relation.source.strip() and relation.target.strip()
    ]
    return GeneratedCandidates(
        paraphrases=texts(candidates.paraphrases),
        queries=texts(candidates.queries),
        terms=texts(candidates.terms),
        answer=answer or None,
        concepts=concepts,
        relations=relations,
    )
