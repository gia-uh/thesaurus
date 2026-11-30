"""Content-addressed incremental build cache."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from thesaurus.compiler.schemas import (
    GeneratedCandidates,
    GenerationRequest,
    TranslationRequest,
)
from thesaurus.compiler.services import (
    GENERATOR_PROMPT_VERSION,
    TRANSLATOR_PROMPT_VERSION,
    EmbeddingProvider,
    Generator,
    Translator,
)
from thesaurus.models import CacheStats

EMBEDDING_CACHE_VERSION = 1


def cache_path(config) -> Path:
    """Resolve the cache directory next to the artifact unless configured."""
    if config.cache.path is not None:
        return Path(config.cache.path)
    return Path(config.output.path).parent / ".thesaurus-cache"


def _key(payload: Any) -> str:
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def generation_key(
    request: GenerationRequest, *, config_hash: str, model: str
) -> str:
    return _key(
        {
            "kind": "generation",
            "version": GENERATOR_PROMPT_VERSION,
            "config": config_hash,
            "model": model,
            "field_id": request.field_id,
            "document_id": request.document_id,
            "field_path": request.field_path,
            "language": request.language,
            "text": request.text,
            "context": request.context,
            "metadata": request.metadata,
            "counts": request.counts,
            "max_chars": request.max_chars,
            "include_concepts": request.include_concepts,
            "include_relations": request.include_relations,
            "max_concepts": request.max_concepts,
            "max_relations": request.max_relations,
        }
    )


def translation_key(
    request: TranslationRequest, *, config_hash: str, model: str
) -> str:
    return _key(
        {
            "kind": "translation",
            "version": TRANSLATOR_PROMPT_VERSION,
            "config": config_hash,
            "model": model,
            "texts": dict(sorted(request.texts.items())),
            "source_language": request.source_language,
            "target_language": request.target_language,
            "context": request.context,
            "glossary": dict(sorted(request.glossary.items())),
            "preserve": sorted(request.preserve),
        }
    )


def embedding_key(text: str, *, model: str) -> str:
    return _key(
        {
            "kind": "embedding",
            "version": EMBEDDING_CACHE_VERSION,
            "model": model,
            "text": text,
        }
    )


class BuildCache:
    """Filesystem cache with atomic writes and per-lookup statistics."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.stats = CacheStats()

    def get_translation(self, key: str) -> dict[str, str] | None:
        data = self._read("translations", key)
        if data is None:
            return None
        texts = data.get("texts")
        if not isinstance(texts, dict) or not all(
            isinstance(item, str) and isinstance(value, str)
            for item, value in texts.items()
        ):
            self._miss()
            return None
        self.stats.hits += 1
        return texts

    def put_translation(self, key: str, texts: dict[str, str]) -> None:
        self._write("translations", key, {"texts": texts})

    def get_generation(self, key: str) -> GeneratedCandidates | None:
        data = self._read("generations", key)
        if data is None:
            return None
        try:
            candidates = GeneratedCandidates.model_validate(data)
        except ValidationError:
            self._miss()
            return None
        self.stats.hits += 1
        return candidates

    def put_generation(self, key: str, candidates: GeneratedCandidates) -> None:
        self._write("generations", key, candidates.model_dump(mode="json"))

    def get_embedding(self, key: str) -> list[float] | None:
        data = self._read("embeddings", key)
        if data is None:
            return None
        vector = data.get("vector")
        if not isinstance(vector, list) or not all(
            isinstance(value, (int, float)) for value in vector
        ):
            self._miss()
            return None
        self.stats.hits += 1
        return [float(value) for value in vector]

    def put_embedding(self, key: str, vector: list[float]) -> None:
        self._write("embeddings", key, {"vector": vector})

    def _read(self, kind: str, key: str) -> dict[str, Any] | None:
        path = self._file(kind, key)
        if not path.is_file():
            self._miss()
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._miss()
            return None
        if not isinstance(data, dict):
            self._miss()
            return None
        return data

    def _write(self, kind: str, key: str, payload: dict[str, Any]) -> None:
        path = self._file(kind, key)
        temporary = path.with_name(f".{path.name}.tmp-{uuid.uuid4().hex[:8]}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            os.replace(temporary, path)
        except OSError:
            self.stats.errors += 1
            with contextlib.suppress(OSError):
                temporary.unlink(missing_ok=True)
            return
        self.stats.writes += 1

    def _file(self, kind: str, key: str) -> Path:
        return self.path / kind / key[:2] / f"{key}.json"

    def _miss(self) -> None:
        self.stats.misses += 1


class CachedGenerator:
    """Cache generated candidates by the full generation request."""

    def __init__(
        self, inner: Generator, cache: BuildCache, *, config_hash: str, model: str
    ) -> None:
        self.inner = inner
        self.cache = cache
        self.config_hash = config_hash
        self.model = model

    async def generate(self, request: GenerationRequest) -> GeneratedCandidates:
        key = generation_key(request, config_hash=self.config_hash, model=self.model)
        cached = self.cache.get_generation(key)
        if cached is not None:
            return cached
        result = await self.inner.generate(request)
        self.cache.put_generation(key, result)
        return result


class CachedTranslator:
    """Cache translations by text batch, context, glossary, and model."""

    def __init__(
        self, inner: Translator, cache: BuildCache, *, config_hash: str, model: str
    ) -> None:
        self.inner = inner
        self.cache = cache
        self.config_hash = config_hash
        self.model = model

    async def translate(self, request: TranslationRequest) -> dict[str, str]:
        key = translation_key(request, config_hash=self.config_hash, model=self.model)
        cached = self.cache.get_translation(key)
        if cached is not None and set(cached) == set(request.texts):
            return cached
        result = await self.inner.translate(request)
        self.cache.put_translation(key, result)
        return result


class CachedEmbedder:
    """Cache embeddings per text and model, batching only cache misses."""

    def __init__(
        self, inner: EmbeddingProvider, cache: BuildCache, *, model: str
    ) -> None:
        self.inner = inner
        self.cache = cache
        self.model = model

    async def embed(self, texts: list[str]) -> list[list[float]]:
        unique = list(dict.fromkeys(texts))
        vectors: dict[str, list[float]] = {}
        missing: list[str] = []
        for text in unique:
            cached = self.cache.get_embedding(embedding_key(text, model=self.model))
            if cached is None:
                missing.append(text)
            else:
                vectors[text] = cached
        if missing:
            fresh = await self.inner.embed(missing)
            if len(fresh) != len(missing):
                raise ValueError("embedder returned a different number of vectors")
            for text, vector in zip(missing, fresh, strict=True):
                self.cache.put_embedding(embedding_key(text, model=self.model), vector)
                vectors[text] = vector
        return [vectors[text] for text in texts]
