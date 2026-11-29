"""Lexical search client over a compiled artifact."""

from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

from thesaurus.artifact import Artifact
from thesaurus.types import FormType, Status
from thesaurus_search.index import SearchIndex, Unit
from thesaurus_search.models import (
    FieldMatch,
    IndexStats,
    QueryTerm,
    SearchHit,
    SearchMode,
    SearchResponse,
)
from thesaurus_search.query import SearchPolicy, expand_query
from thesaurus_search.text import extract_phrases, tokenize

BM25_K1 = 1.2
BM25_B = 0.75


class SearchClient:
    """Read-only lexical search over one artifact.

    The default mode is fuzzy. Use ``mode="prefix"`` for exact plus prefix
    matching, or ``mode="exact"`` for strict token equality.
    """

    def __init__(
        self,
        artifact: Artifact,
        *,
        index: SearchIndex | None = None,
        policy: SearchPolicy | None = None,
    ) -> None:
        self.artifact = artifact
        self.index = index or SearchIndex(artifact)
        self.policy = policy or SearchPolicy()

    @classmethod
    def open(
        cls, path: str | Path, *, policy: SearchPolicy | None = None
    ) -> SearchClient:
        """Open an artifact and build the search index."""
        return cls(Artifact.open(path), policy=policy)

    @property
    def stats(self) -> IndexStats:
        return self.index.stats

    def search(
        self,
        query: str,
        *,
        mode: SearchMode | str = SearchMode.FUZZY,
        language: str | None = None,
        limit: int = 10,
        offset: int = 0,
        view: str | None = None,
        statuses: set[Status] | None = None,
        field_paths: set[str] | None = None,
        form_types: set[FormType] | None = None,
        expand: bool = True,
        min_score: float = 0.0,
    ) -> SearchResponse:
        """Search the artifact and return ranked document hits."""
        if limit < 0 or offset < 0:
            raise ValueError("limit and offset must be non-negative")
        mode = SearchMode(mode)
        started = time.perf_counter()

        languages = {language} if language else None
        paths = set(field_paths) if field_paths else None
        types = set(form_types) if form_types else None
        allowed_statuses: set[Status] | None = (
            set(statuses) if statuses is not None else {Status.PROPOSED, Status.APPROVED}
        )
        depth = self.policy.expansion_depth
        if view is not None:
            selected = self.index.view(view)
            if languages is None and selected.languages:
                languages = set(selected.languages)
            if paths is None and selected.field_paths:
                paths = set(selected.field_paths)
            if types is None and selected.form_types:
                types = set(selected.form_types)
            if statuses is None:
                allowed_statuses = set(selected.statuses)
            depth = selected.max_depth

        remainder, phrases = extract_phrases(query)
        tokens = list(
            dict.fromkeys(
                tokenize(remainder)
                + [token for phrase in phrases for token in tokenize(phrase)]
            )
        )
        if not tokens:
            return self._empty(query, mode, offset, limit, started)

        policy = replace(self.policy, expansion_depth=depth)
        query_terms = expand_query(
            self.index,
            tokens,
            mode=mode,
            expand=expand and mode == SearchMode.FUZZY and depth > 0,
            policy=policy,
        )
        if not query_terms:
            return self._empty(query, mode, offset, limit, started)

        unit_scores: dict[str, float] = defaultdict(float)
        unit_terms: dict[str, list[QueryTerm]] = defaultdict(list)
        unit_phrases: dict[str, list[str]] = defaultdict(list)
        units = self.index.units
        total_units = max(len(units), 1)

        for query_term in query_terms:
            postings = self.index.postings.get(query_term.term)
            if not postings:
                continue
            document_frequency = self.index.term_df.get(query_term.term, 0)
            inverse_frequency = math.log(
                1.0 + (total_units - document_frequency + 0.5) / (document_frequency + 0.5)
            )
            for unit_id, frequency in postings.items():
                unit = units[unit_id]
                if not self._allowed(unit, languages, paths, types, allowed_statuses):
                    continue
                bm25 = _bm25(frequency, unit, self.index.avg_length)
                unit_scores[unit_id] += (
                    inverse_frequency
                    * bm25
                    * query_term.weight
                    * unit.weight
                )
                unit_terms[unit_id].append(query_term)

        if not unit_scores:
            return self._empty(query, mode, offset, limit, started)

        for unit_id in list(unit_scores):
            unit = units[unit_id]
            for phrase in phrases:
                if phrase in unit.normalized_text:
                    unit_scores[unit_id] *= self.policy.phrase_boost
                    unit_phrases[unit_id].append(phrase)

        field_units: dict[str, list[str]] = defaultdict(list)
        for unit_id in unit_scores:
            field_units[units[unit_id].field_id].append(unit_id)

        fields: dict[str, FieldMatch] = {}
        for field_id, matched_units in field_units.items():
            matched_units.sort(
                key=lambda unit_id: (-unit_scores[unit_id], unit_id)
            )
            ranked_scores = [unit_scores[unit_id] for unit_id in matched_units]
            score = ranked_scores[0] + 0.3 * sum(ranked_scores[1:])
            best = units[matched_units[0]]
            matched_terms: list[str] = []
            matched_forms: list[str] = []
            reasons: list[str] = []
            for unit_id in matched_units:
                unit = units[unit_id]
                if unit.kind == "form":
                    matched_forms.append(unit.text)
                for query_term in unit_terms[unit_id]:
                    matched_terms.append(query_term.term)
                    reason = f"{query_term.reason}:{query_term.term}"
                    if query_term.edit_distance is not None:
                        reason += f":d{query_term.edit_distance}"
                    reasons.append(reason)
                for phrase in unit_phrases[unit_id]:
                    reasons.append(f"phrase:{phrase}")
            source_field = self.index.fields[field_id]
            fields[field_id] = FieldMatch(
                field_id=field_id,
                path=source_field.path,
                language=best.language,
                text=source_field.text,
                score=round(score, 6),
                matched_terms=_unique(matched_terms),
                matched_forms=_unique(matched_forms),
                reasons=_unique(reasons),
            )

        document_scores: dict[str, float] = defaultdict(float)
        document_fields: dict[str, list[FieldMatch]] = defaultdict(list)
        for field_id, field_match in fields.items():
            document_id = self.index.fields[field_id].document_id
            document_scores[document_id] += field_match.score
            document_fields[document_id].append(field_match)

        ranked_documents = [
            (document_id, score)
            for document_id, score in document_scores.items()
            if score >= min_score
        ]
        ranked_documents.sort(key=lambda item: (-item[1], item[0]))
        total = len(ranked_documents)
        page = ranked_documents[offset : offset + limit]

        hits: list[SearchHit] = []
        for document_id, score in page:
            document = self.index.documents[document_id]
            top_fields = sorted(
                document_fields[document_id],
                key=lambda item: (-item.score, item.field_id),
            )[:5]
            hits.append(
                SearchHit(
                    document_id=document_id,
                    language=document.language,
                    score=round(score, 6),
                    matched_terms=_unique(
                        term for field in top_fields for term in field.matched_terms
                    ),
                    fields=top_fields,
                )
            )

        return SearchResponse(
            query=query,
            mode=mode,
            total=total,
            offset=offset,
            limit=limit,
            hits=hits,
            query_terms=query_terms,
            index=self.index.stats,
            took_ms=round((time.perf_counter() - started) * 1000, 3),
        )

    def _empty(
        self,
        query: str,
        mode: SearchMode,
        offset: int,
        limit: int,
        started: float,
    ) -> SearchResponse:
        return SearchResponse(
            query=query,
            mode=mode,
            total=0,
            offset=offset,
            limit=limit,
            query_terms=[],
            index=self.index.stats,
            took_ms=round((time.perf_counter() - started) * 1000, 3),
        )

    @staticmethod
    def _allowed(
        unit: Unit,
        languages: set[str] | None,
        paths: set[str] | None,
        form_types: set[FormType] | None,
        statuses: set[Status],
    ) -> bool:
        if languages is not None and unit.language not in languages:
            return False
        if paths is not None and unit.path not in paths:
            return False
        if unit.kind == "form" and form_types is not None and unit.form_type not in form_types:
            return False
        return unit.status is None or unit.status in statuses

def _bm25(frequency: int, unit: Unit, average_length: float) -> float:
    length_ratio = len(unit.tokens) / max(average_length, 1.0)
    denominator = frequency + BM25_K1 * (1.0 - BM25_B + BM25_B * length_ratio)
    return frequency * (BM25_K1 + 1.0) / denominator


def _unique(values) -> list[str]:
    return list(dict.fromkeys(values))
