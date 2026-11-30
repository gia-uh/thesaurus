"""Compiler core: records in, layered artifact out."""

from __future__ import annotations

import asyncio
import inspect
import re
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from thesaurus.adapters.registry import AdapterRegistry
from thesaurus.artifact.writer import write_artifact
from thesaurus.compiler.cache import (
    BuildCache,
    CachedEmbedder,
    CachedGenerator,
    CachedTranslator,
    cache_path,
)
from thesaurus.compiler.context import ContextBuilder
from thesaurus.compiler.glossary import Glossary
from thesaurus.compiler.graph import (
    ConceptMention,
    RelationMention,
    build_graph,
    link_forms,
)
from thesaurus.compiler.schemas import (
    GeneratedCandidates,
    GenerationRequest,
    TranslationRequest,
)
from thesaurus.compiler.select import (
    Pick,
    cosine,
    rank_by_similarity,
    select_diverse,
)
from thesaurus.compiler.services import (
    EmbeddingProvider,
    Generator,
    LazyEmbedder,
    LazyGenerator,
    LazyTranslator,
    LingoEmbedder,
    LingoGenerator,
    LingoTranslator,
    Translator,
)
from thesaurus.config import CompilerConfig
from thesaurus.ids import config_hash, stable_id
from thesaurus.models import (
    AuditEvent,
    BuildProgress,
    BuildResult,
    Document,
    FieldRecord,
    Form,
    Provenance,
    Record,
    Scores,
    SourceInfo,
    Translation,
    View,
)
from thesaurus.normalize import normalize
from thesaurus.types import FormType, InputFormat, Status, TranslationStrategy

_SLUG = re.compile(r"[^a-z0-9]+")


@dataclass(slots=True)
class _Unit:
    record: Record
    field: FieldRecord
    language: str
    text: str
    translated: bool = False


@dataclass(slots=True)
class _Generated:
    unit: _Unit
    candidates: GeneratedCandidates


@dataclass(slots=True)
class _Candidate:
    type: FormType
    text: str
    normalized: str


@dataclass(slots=True)
class _Selection:
    unit: _Unit
    forms: list[Form] = field(default_factory=list)


class Compiler:
    """Build an artifact from a configured corpus.

    Model services can be injected for tests or alternative providers. When
    omitted, OpenAI-compatible lingo clients are created from the configuration.
    """

    def __init__(
        self,
        config: CompilerConfig,
        *,
        generator: Generator | None = None,
        translator: Translator | None = None,
        embedder: EmbeddingProvider | None = None,
    ) -> None:
        self.config = config
        self._context = ContextBuilder(config)
        self._glossary = Glossary.load(config.translation.glossary)
        self._config_hash = config_hash(config)
        self._cache: BuildCache | None = None

        base_generator = generator or LazyGenerator(lambda: LingoGenerator(config))
        base_translator = translator or LazyTranslator(lambda: LingoTranslator(config))
        base_embedder = embedder or LazyEmbedder(lambda: LingoEmbedder(config))
        if config.cache.enabled:
            cache = BuildCache(cache_path(config))
            self._generator = CachedGenerator(
                base_generator,
                cache,
                config_hash=self._config_hash,
                model=config.models.llm,
            )
            self._translator = CachedTranslator(
                base_translator,
                cache,
                config_hash=self._config_hash,
                model=config.models.llm,
            )
            self._embedder = CachedEmbedder(
                base_embedder,
                cache,
                model=f"{config.models.embedding}::{config.models.base_url or ''}",
            )
            self._cache = cache
        else:
            self._generator = base_generator
            self._translator = base_translator
            self._embedder = base_embedder

    async def build(
        self,
        records: Iterable[Record] | None = None,
        *,
        progress: Callable[[BuildProgress], Any] | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> BuildResult:
        """Compile the corpus and write the artifact."""
        started_at = datetime.now(UTC)
        started = time.perf_counter()
        warnings: list[str] = []
        audit: list[AuditEvent] = []

        await self._emit(progress, "load", 0.0, "reading corpus")
        if records is None:
            adapter = AdapterRegistry().get(self.config)
            record_list = list(adapter.read(self.config))
            adapter_name = adapter.name
        else:
            record_list = list(records)
            adapter_name = "inline"
        record_list.sort(key=lambda record: record.id)
        if not record_list:
            raise ValueError("corpus produced no records")
        duplicates = len(record_list) - len({record.id for record in record_list})
        if duplicates:
            raise ValueError(f"corpus contains {duplicates} duplicate document id(s)")

        documents, fields, units = self._materialize(record_list, warnings)
        artifact_id = self._artifact_id()
        audit.append(
            AuditEvent(
                event="build_started",
                target_id=artifact_id,
                details={"documents": len(documents), "fields": len(fields)},
            )
        )
        await self._emit(
            progress,
            "load",
            0.05,
            f"{len(documents)} documents, {len(fields)} fields",
            {"documents": len(documents), "fields": len(fields)},
        )
        self._check_cancel(cancel_event)

        generated: list[_Generated] = []
        if self.config.translation.strategy == TranslationStrategy.TRANSLATE_SOURCE:
            units.extend(
                await self._translate_units(units, warnings, progress, cancel_event)
            )
        generated = await self._generate(units, warnings, progress, cancel_event)
        self._check_cancel(cancel_event)

        strategy = self.config.translation.strategy
        selections: list[_Selection] = []
        if strategy == TranslationStrategy.TRANSLATE_CANDIDATES:
            translated = await self._translate_candidate_sets(
                generated, warnings, progress, cancel_event
            )
            selections = await self._select_many(
                translated, warnings, progress, cancel_event
            )
        elif strategy == TranslationStrategy.SELECT_THEN_TRANSLATE:
            selected = await self._select_many(
                [item for item in generated if not item.unit.translated],
                warnings,
                progress,
                cancel_event,
            )
            selections = selected
            translated_forms = await self._translate_selected(
                selected, warnings, progress, cancel_event
            )
            selections.extend(translated_forms)
        else:
            selections = await self._select_many(
                generated, warnings, progress, cancel_event
            )

        forms_by_id = {
            form.id: form for selection in selections for form in selection.forms
        }
        forms = sorted(forms_by_id.values(), key=lambda form: form.id)
        self._check_cancel(cancel_event)

        await self._emit(progress, "graph", 0.86, "building concepts and relations")
        include_concepts = self.config.generation.concepts
        include_relations = self.config.generation.relations
        graph = build_graph(
            self._concept_mentions(generated) if include_concepts else [],
            self._relation_mentions(generated)
            if include_concepts and include_relations
            else [],
            model=self.config.models.llm,
            config_hash=self._config_hash,
            include_relations=include_relations,
            include_cooccurrence=self.config.generation.cooccurrence,
        )
        links = graph.links + link_forms(
            forms,
            graph.concepts,
            model=self.config.models.llm,
            config_hash=self._config_hash,
        )
        links.sort(key=lambda link: link.id)
        views = self._views(forms)
        audit.extend(self._audit_events(artifact_id, documents, fields, forms, graph))
        await self._emit(
            progress,
            "graph",
            0.92,
            f"{len(graph.concepts)} concepts, {len(graph.relations)} relations",
            {"concepts": len(graph.concepts), "relations": len(graph.relations)},
        )
        self._check_cancel(cancel_event)
        if self._cache is not None and self._cache.stats.errors:
            warnings.append(
                f"cache had {self._cache.stats.errors} error(s); "
                "the build continued without those entries"
            )

        await self._emit(progress, "write", 0.94, "writing artifact")
        manifest = write_artifact(
            path=self.config.output.path,
            artifact_id=artifact_id,
            config=self.config,
            source=SourceInfo(
                path=(
                    self.config.input.path.name
                    if self.config.input.path
                    else "inline"
                ),
                format=self._input_format().value,
                adapter=adapter_name,
                records=len(record_list),
            ),
            documents=documents,
            fields=fields,
            forms=forms,
            concepts=graph.concepts,
            relations=graph.relations,
            links=links,
            views=views,
            audit=audit,
            warnings=warnings,
        )

        finished_at = datetime.now(UTC)
        duration_ms = int((time.perf_counter() - started) * 1000)
        await self._emit(progress, "done", 1.0, "artifact written", manifest.counts)
        return BuildResult(
            artifact_id=artifact_id,
            path=self.config.output.path,
            manifest=manifest,
            counts=manifest.counts,
            warnings=warnings,
            cache=self._cache.stats.model_copy() if self._cache else None,
            started_at=started_at,
            finished_at=finished_at,
            duration_ms=duration_ms,
        )

    # -- materialization -------------------------------------------------

    def _materialize(
        self, records: Sequence[Record], warnings: list[str]
    ) -> tuple[list[Document], list[FieldRecord], list[_Unit]]:
        documents: list[Document] = []
        fields: list[FieldRecord] = []
        units: list[_Unit] = []
        for record in records:
            document = Document(
                id=record.id,
                language=record.language,
                fields=dict(record.fields),
                translations=dict(record.translations),
                metadata=dict(record.metadata),
                source=record.source,
                provenance=Provenance(
                    method="adapter",
                    config_hash=self._config_hash,
                    source_language=record.language,
                ),
            )
            documents.append(document)
            for path, text in record.fields.items():
                field_id = stable_id("field", record.id, path)
                translations: dict[str, Translation] = {}
                for language, values in record.translations.items():
                    if path in values and values[path].strip():
                        translations[language] = Translation(
                            text=values[path],
                            status=Status.PROPOSED,
                            provenance=Provenance(
                                method="provided",
                                config_hash=self._config_hash,
                                source_language=record.language,
                                translated_from=record.language,
                            ),
                        )
                field_record = FieldRecord(
                    id=field_id,
                    document_id=record.id,
                    path=path,
                    text=text,
                    language=record.language,
                    translations=translations,
                )
                fields.append(field_record)
                units.append(_Unit(record, field_record, record.language, text))
                if not text.strip():
                    warnings.append(f"empty field skipped: {field_id}")
        return documents, fields, units

    # -- translation -----------------------------------------------------

    async def _translate_units(
        self,
        units: list[_Unit],
        warnings: list[str],
        progress: Callable[[BuildProgress], Any] | None,
        cancel_event: asyncio.Event | None,
    ) -> list[_Unit]:
        targets = self.config.languages.targets
        if not targets:
            return []
        jobs: list[tuple[_Unit, str]] = []
        extra: list[_Unit] = []
        for unit in units:
            if not unit.text.strip():
                continue
            for target in targets:
                if target == unit.field.language:
                    continue
                existing = unit.field.translations.get(target)
                if existing is not None:
                    extra.append(
                        _Unit(unit.record, unit.field, target, existing.text, True)
                    )
                else:
                    jobs.append((unit, target))
        if not jobs:
            return extra

        await self._emit(
            progress, "translate", 0.08, f"translating {len(jobs)} field variants"
        )
        semaphore = asyncio.Semaphore(self.config.generation.max_concurrency)

        async def run(unit: _Unit, target: str) -> tuple[_Unit, str]:
            async with semaphore:
                self._check_cancel(cancel_event)
                context = self._context.build(unit.record, unit.field.path, unit.text)
                translated = await self._translator.translate(
                    TranslationRequest(
                        texts={"text": self._clip(unit.text)},
                        source_language=unit.field.language,
                        target_language=target,
                        context=context,
                        glossary=self._glossary.for_text(unit.text, target),
                        preserve=self.config.translation.preserve,
                    )
                )
                return unit, translated["text"]

        results = await asyncio.gather(
            *(run(unit, target) for unit, target in jobs), return_exceptions=True
        )
        for completed, ((unit, target), result) in enumerate(
            zip(jobs, results, strict=True), 1
        ):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                warning = f"translation failed for {unit.field.id} ({target}): {result}"
                warnings.append(warning)
            else:
                translated_unit, text = result
                translated_unit.field.translations[target] = Translation(
                    text=text,
                    status=Status.PROPOSED,
                    provenance=Provenance(
                        method="llm",
                        model=self.config.models.llm,
                        config_hash=self._config_hash,
                        source_language=unit.field.language,
                        translated_from=unit.field.language,
                    ),
                )
                extra.append(
                    _Unit(unit.record, unit.field, target, text, translated=True)
                )
            await self._emit(
                progress,
                "translate",
                0.08 + 0.14 * completed / len(jobs),
                f"translated {completed}/{len(jobs)}",
            )
        extra.sort(key=lambda item: (item.field.id, item.language))
        return extra

    async def _translate_candidate_sets(
        self,
        generated: list[_Generated],
        warnings: list[str],
        progress: Callable[[BuildProgress], Any] | None,
        cancel_event: asyncio.Event | None,
    ) -> list[_Generated]:
        targets = self.config.languages.targets
        if not targets:
            return generated
        await self._emit(progress, "translate", 0.30, "translating candidates")
        semaphore = asyncio.Semaphore(self.config.generation.max_concurrency)

        async def translate_one(
            item: _Generated, target: str
        ) -> tuple[_Generated, str, dict[str, str]] | None:
            payload = _candidate_payload(item.candidates)
            if not payload:
                return None
            async with semaphore:
                self._check_cancel(cancel_event)
                context = self._context.build(
                    item.unit.record, item.unit.field.path, item.unit.text
                )
                translated = await self._translator.translate(
                    TranslationRequest(
                        texts=payload,
                        source_language=item.unit.field.language,
                        target_language=target,
                        context=context,
                        glossary=self._glossary.for_text(item.unit.text, target),
                        preserve=self.config.translation.preserve,
                    )
                )
            return item, target, translated

        jobs = [
            (item, target)
            for item in generated
            for target in targets
            if target != item.unit.field.language
        ]
        results = await asyncio.gather(
            *(translate_one(item, target) for item, target in jobs),
            return_exceptions=True,
        )
        extra: list[_Generated] = []
        for (item, target), result in zip(jobs, results, strict=True):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                warnings.append(
                    f"candidate translation failed for {item.unit.field.id} "
                    f"({target}): {result}"
                )
                continue
            if result is None:
                continue
            source_item, target_language, translated = result
            extra.append(
                _Generated(
                    unit=_Unit(
                        source_item.unit.record,
                        source_item.unit.field,
                        target_language,
                        source_item.unit.text,
                        True,
                    ),
                    candidates=_candidates_from_payload(translated),
                )
            )
        return generated + extra

    async def _translate_selected(
        self,
        selections: list[_Selection],
        warnings: list[str],
        progress: Callable[[BuildProgress], Any] | None,
        cancel_event: asyncio.Event | None,
    ) -> list[_Selection]:
        targets = self.config.languages.targets
        if not targets:
            return []
        jobs = [
            (selection, target)
            for selection in selections
            for target in targets
            if selection.forms and target != selection.unit.field.language
        ]
        if not jobs:
            return []
        await self._emit(progress, "translate", 0.76, "translating selected forms")
        semaphore = asyncio.Semaphore(self.config.generation.max_concurrency)

        async def translate_forms(
            selection: _Selection, target: str
        ) -> tuple[_Selection, str, dict[str, str]]:
            texts = {
                f"text{index}": form.text
                for index, form in enumerate(selection.forms)
            }
            async with semaphore:
                self._check_cancel(cancel_event)
                context = self._context.build(
                    selection.unit.record,
                    selection.unit.field.path,
                    selection.unit.text,
                )
                translated = await self._translator.translate(
                    TranslationRequest(
                        texts=texts,
                        source_language=selection.unit.field.language,
                        target_language=target,
                        context=context,
                        glossary=self._glossary.for_text(selection.unit.text, target),
                        preserve=self.config.translation.preserve,
                    )
                )
            return selection, target, translated

        results = await asyncio.gather(
            *(translate_forms(selection, target) for selection, target in jobs),
            return_exceptions=True,
        )
        translated_selections: list[_Selection] = []
        for (selection, target), result in zip(jobs, results, strict=True):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                warnings.append(
                    f"form translation failed for {selection.unit.field.id} "
                    f"({target}): {result}"
                )
                continue
            source_selection, target_language, translated = result
            forms = []
            for index, form in enumerate(source_selection.forms):
                key = f"text{index}"
                text = translated.get(key)
                if not text:
                    continue
                normalized = normalize(text)
                forms.append(
                    Form(
                        id=stable_id(
                            "form",
                            form.field_id,
                            target_language,
                            form.type,
                            normalized,
                        ),
                        field_id=form.field_id,
                        document_id=form.document_id,
                        language=target_language,
                        type=form.type,
                        text=text,
                        normalized=normalized,
                        evidence=form.text,
                        scores=form.scores.model_copy(),
                        provenance=Provenance(
                            method="translation",
                            model=self.config.models.llm,
                            config_hash=self._config_hash,
                            source_language=source_selection.unit.field.language,
                            translated_from=source_selection.unit.field.language,
                        ),
                        status=Status.PROPOSED,
                    )
                )
            translated_selections.append(_Selection(source_selection.unit, forms))
        return translated_selections

    # -- generation ------------------------------------------------------

    async def _generate(
        self,
        units: list[_Unit],
        warnings: list[str],
        progress: Callable[[BuildProgress], Any] | None,
        cancel_event: asyncio.Event | None,
    ) -> list[_Generated]:
        active = [unit for unit in units if unit.text.strip()]
        if not active:
            return []
        await self._emit(progress, "generate", 0.26, f"generating {len(active)} fields")
        semaphore = asyncio.Semaphore(self.config.generation.max_concurrency)
        multiplier = self.config.generation.candidate_multiplier
        counts = {
            "paraphrase": self.config.forms.paraphrases * multiplier,
            "query": self.config.forms.queries * multiplier,
            "term": self.config.forms.terms * multiplier,
            "answer": self.config.forms.answer * multiplier,
        }
        include_concepts = self.config.generation.concepts
        include_relations = self.config.generation.relations
        if not any(counts.values()) and not (include_concepts or include_relations):
            await self._emit(progress, "generate", 0.64, "generation disabled")
            return []

        async def run(unit: _Unit) -> GeneratedCandidates:
            async with semaphore:
                self._check_cancel(cancel_event)
                context = self._context.build(unit.record, unit.field.path, unit.text)
                return await self._generator.generate(
                    GenerationRequest(
                        field_id=unit.field.id,
                        document_id=unit.record.id,
                        field_path=unit.field.path,
                        language=unit.language,
                        text=self._clip(unit.text),
                        context=context,
                        metadata=unit.record.metadata,
                        counts=counts,
                        max_chars=self.config.generation.max_form_chars,
                        include_concepts=include_concepts,
                        include_relations=include_relations,
                        max_concepts=self.config.generation.max_concepts,
                        max_relations=self.config.generation.max_relations,
                    )
                )

        results = await asyncio.gather(*(run(unit) for unit in active), return_exceptions=True)
        generated: list[_Generated] = []
        for completed, (unit, result) in enumerate(
            zip(active, results, strict=True), 1
        ):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                warnings.append(
                    f"generation failed for {unit.field.id} ({unit.language}): {result}"
                )
            else:
                generated.append(
                    _Generated(unit, self._limit_candidates(result))
                )
            await self._emit(
                progress,
                "generate",
                0.26 + 0.38 * completed / len(active),
                f"generated {completed}/{len(active)}",
            )
        generated.sort(key=lambda item: (item.unit.field.id, item.unit.language))
        return generated

    def _limit_candidates(self, candidates: GeneratedCandidates) -> GeneratedCandidates:
        """Apply deterministic limits to model-declared concepts and relations."""
        if not self.config.generation.concepts:
            concepts = []
        else:
            concepts = []
            seen_concepts: set[str] = set()
            for concept in candidates.concepts:
                key = normalize(concept.label)
                if not key or key in seen_concepts:
                    continue
                seen_concepts.add(key)
                concepts.append(concept)
                if len(concepts) >= self.config.generation.max_concepts:
                    break

        relations: list = []
        if self.config.generation.relations:
            allowed = {normalize(concept.label) for concept in concepts}
            seen_relations: set[tuple[str, str, str]] = set()
            for relation in candidates.relations:
                source = normalize(relation.source)
                target = normalize(relation.target)
                if source not in allowed or target not in allowed or source == target:
                    continue
                key = (source, target, relation.type.value)
                if key in seen_relations:
                    continue
                seen_relations.add(key)
                relations.append(relation)
                if len(relations) >= self.config.generation.max_relations:
                    break
        return candidates.model_copy(
            update={"concepts": concepts, "relations": relations}
        )

    # -- selection -------------------------------------------------------

    async def _select_many(
        self,
        generated: list[_Generated],
        warnings: list[str],
        progress: Callable[[BuildProgress], Any] | None,
        cancel_event: asyncio.Event | None,
    ) -> list[_Selection]:
        if not generated:
            return []
        await self._emit(progress, "select", 0.66, f"selecting {len(generated)} fields")
        semaphore = asyncio.Semaphore(self.config.generation.max_concurrency)

        async def run(item: _Generated) -> list[Form]:
            async with semaphore:
                self._check_cancel(cancel_event)
                return await self._select(item, warnings)

        results = await asyncio.gather(*(run(item) for item in generated), return_exceptions=True)
        selections: list[_Selection] = []
        for completed, (item, result) in enumerate(
            zip(generated, results, strict=True), 1
        ):
            if isinstance(result, BaseException):
                if isinstance(result, asyncio.CancelledError):
                    raise result
                warnings.append(
                    f"selection failed for {item.unit.field.id} ({item.unit.language}): {result}"
                )
                selections.append(_Selection(item.unit))
            else:
                selections.append(_Selection(item.unit, result))
            await self._emit(
                progress,
                "select",
                0.66 + 0.19 * completed / len(generated),
                f"selected {completed}/{len(generated)}",
            )
        return selections

    async def _select(self, item: _Generated, warnings: list[str]) -> list[Form]:
        unit = item.unit
        candidates = self._candidates(item.candidates, unit.text)
        if not candidates:
            return []
        anchor = self._clip(unit.text)
        texts = [anchor] + [candidate.text for candidate in candidates]
        try:
            vectors = await self._embedder.embed(texts)
        except Exception as exc:  # noqa: BLE001 - a failed embed must not abort a build
            warnings.append(f"embedding failed for {unit.field.id} ({unit.language}): {exc}")
            vectors = [[0.0] for _ in texts]
        if len(vectors) != len(texts):
            raise ValueError("embedder returned a different number of vectors")
        anchor_vector = vectors[0]
        candidate_vectors = vectors[1:]

        forms: list[Form] = []
        for form_type in (
            FormType.PARAPHRASE,
            FormType.QUERY,
            FormType.TERM,
            FormType.ANSWER,
        ):
            indices = [
                index for index, candidate in enumerate(candidates) if candidate.type == form_type
            ]
            count = self.config.forms.count(form_type)
            if not indices or count <= 0:
                continue
            similarities = [
                self._similarity(anchor_vector, candidate_vectors[index])
                for index in indices
            ]
            type_vectors = [candidate_vectors[index] for index in indices]
            threshold_config = self._threshold(form_type)
            if threshold_config is not None:
                picks, threshold = select_diverse(
                    similarities, type_vectors, threshold_config, count
                )
            else:
                picks, threshold = rank_by_similarity(similarities, None, count)
            for pick in picks:
                candidate = candidates[indices[pick.index]]
                forms.append(
                    self._form(unit, candidate, pick, threshold, item.unit.translated)
                )
        return forms

    def _candidates(self, generated: GeneratedCandidates, anchor: str) -> list[_Candidate]:
        anchor_normalized = normalize(anchor)
        raw: list[tuple[FormType, str]] = []
        raw.extend((FormType.PARAPHRASE, text) for text in generated.paraphrases)
        raw.extend((FormType.QUERY, text) for text in generated.queries)
        raw.extend((FormType.TERM, text) for text in generated.terms)
        if generated.answer:
            raw.append((FormType.ANSWER, generated.answer))
        candidates: list[_Candidate] = []
        seen: set[tuple[FormType, str]] = set()
        for form_type, text in raw:
            text = " ".join(text.split())[: self.config.generation.max_form_chars]
            normalized = normalize(text)
            if not text or not normalized or normalized == anchor_normalized:
                continue
            if (form_type, normalized) in seen:
                continue
            seen.add((form_type, normalized))
            candidates.append(_Candidate(form_type, text, normalized))
        return candidates

    def _form(
        self,
        unit: _Unit,
        candidate: _Candidate,
        pick: Pick,
        threshold: float | None,
        translated: bool,
    ) -> Form:
        return Form(
            id=stable_id(
                "form", unit.field.id, unit.language, candidate.type, candidate.normalized
            ),
            field_id=unit.field.id,
            document_id=unit.record.id,
            language=unit.language,
            type=candidate.type,
            text=candidate.text,
            normalized=candidate.normalized,
            scores=Scores(
                semantic_similarity=round(pick.similarity, 6),
                diversity=None if pick.diversity is None else round(pick.diversity, 6),
                threshold=None if threshold is None else round(threshold, 6),
                rank=pick.rank,
            ),
            provenance=Provenance(
                method="llm",
                model=self.config.models.llm,
                config_hash=self._config_hash,
                source_language=unit.field.language,
                translated_from=unit.field.language if translated else None,
            ),
            status=Status.PROPOSED,
        )

    def _threshold(self, form_type: FormType):
        thresholds = self.config.selection.thresholds
        return {
            FormType.PARAPHRASE: thresholds.paraphrases,
            FormType.QUERY: thresholds.queries,
            FormType.TERM: thresholds.terms,
            FormType.ANSWER: thresholds.answer,
        }[form_type]

    @staticmethod
    def _similarity(anchor: list[float], vector: list[float]) -> float:
        return cosine(anchor, vector)

    # -- graph -----------------------------------------------------------

    def _concept_mentions(self, generated: list[_Generated]) -> list[ConceptMention]:
        mentions: list[ConceptMention] = []
        for item in generated:
            for concept in item.candidates.concepts:
                label = " ".join(concept.label.split())
                if not label:
                    continue
                mentions.append(
                    ConceptMention(
                        language=item.unit.language,
                        field_id=item.unit.field.id,
                        label=label,
                        definition=concept.definition,
                    )
                )
        return mentions

    def _relation_mentions(self, generated: list[_Generated]) -> list[RelationMention]:
        mentions: list[RelationMention] = []
        for item in generated:
            for relation in item.candidates.relations:
                mentions.append(
                    RelationMention(
                        language=item.unit.language,
                        field_id=item.unit.field.id,
                        source=relation.source,
                        target=relation.target,
                        type=relation.type,
                    )
                )
        return mentions

    # -- views and audit -------------------------------------------------

    def _views(self, forms: list[Form]) -> list[View]:
        languages = sorted({form.language for form in forms}) or [
            self.config.languages.source
        ]
        views = [
            View(
                id="default",
                statuses=[Status.PROPOSED, Status.APPROVED],
                max_depth=1,
            ),
            View(id="approved", statuses=[Status.APPROVED], max_depth=1),
        ]
        views.extend(
            View(
                id=f"lang-{language}",
                languages=[language],
                statuses=[Status.PROPOSED, Status.APPROVED],
                max_depth=1,
            )
            for language in languages
        )
        return views

    def _audit_events(
        self,
        artifact_id: str,
        documents: list[Document],
        fields: list[FieldRecord],
        forms: list[Form],
        graph: Any,
    ) -> list[AuditEvent]:
        return [
            AuditEvent(
                event="corpus_loaded",
                target_id=artifact_id,
                details={"documents": len(documents), "fields": len(fields)},
            ),
            AuditEvent(
                event="forms_selected",
                target_id=artifact_id,
                details={"forms": len(forms)},
            ),
            AuditEvent(
                event="graph_built",
                target_id=artifact_id,
                details={
                    "concepts": len(graph.concepts),
                    "relations": len(graph.relations),
                },
            ),
            AuditEvent(event="build_finished", target_id=artifact_id),
        ]

    # -- helpers ---------------------------------------------------------

    def _clip(self, text: str) -> str:
        return text[: self.config.generation.max_field_chars]

    def _artifact_id(self) -> str:
        if self.config.output.artifact_id:
            return self.config.output.artifact_id
        name = self.config.output.path.name
        slug = _SLUG.sub("-", name.casefold()).strip("-")
        return slug or "artifact"

    def _input_format(self) -> InputFormat:
        fmt = self.config.input.format
        if fmt != InputFormat.AUTO:
            return fmt
        path = self.config.input.path
        if path is None:
            return InputFormat.JSON
        suffix = path.suffix.lower().lstrip(".")
        try:
            return InputFormat(suffix)
        except ValueError:
            return InputFormat.JSON

    @staticmethod
    def _check_cancel(cancel_event: asyncio.Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError

    @staticmethod
    async def _emit(
        progress: Callable[[BuildProgress], Any] | None,
        phase: str,
        value: float,
        message: str,
        counts: dict[str, int] | None = None,
    ) -> None:
        if progress is None:
            return
        result = progress(
            BuildProgress(
                phase=phase,
                progress=min(max(value, 0.0), 1.0),
                message=message,
                counts=counts or {},
            )
        )
        if inspect.isawaitable(result):
            await result


def _candidate_payload(candidates: GeneratedCandidates) -> dict[str, str]:
    payload: dict[str, str] = {}
    for prefix, values in (
        ("p", candidates.paraphrases),
        ("q", candidates.queries),
        ("t", candidates.terms),
    ):
        payload.update({f"{prefix}{index}": text for index, text in enumerate(values)})
    if candidates.answer:
        payload["a"] = candidates.answer
    return payload


def _candidates_from_payload(payload: dict[str, str]) -> GeneratedCandidates:
    def collect(prefix: str) -> list[str]:
        keys = sorted(
            (key for key in payload if key.startswith(prefix) and key[1:].isdigit()),
            key=lambda key: int(key[1:]),
        )
        return [payload[key] for key in keys]

    return GeneratedCandidates(
        paraphrases=collect("p"),
        queries=collect("q"),
        terms=collect("t"),
        answer=payload.get("a"),
    )


async def compile_records(
    records: Iterable[Record], config: CompilerConfig, **kwargs: Any
) -> BuildResult:
    """Compile explicit records with the default model services."""
    return await Compiler(config).build(records, **kwargs)
