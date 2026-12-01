"""Lexical search client over a compiled artifact."""

from __future__ import annotations

import math
import time
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from thesaurus.artifact import Artifact
from thesaurus.types import FormType, Status
from thesaurus_search.index import SearchIndex, Unit
from thesaurus_search.models import (
    FieldMatch,
    Highlight,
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

    def close(self) -> None:
        """Release a temporary bundle extraction, if any."""
        self.artifact.close()

    def __enter__(self) -> SearchClient:
        return self

    def __exit__(self, *_args) -> None:
        self.close()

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
        field_boosts: dict[str, float] | None = None,
        facets: list[str] | None = None,
        min_should_match: int | None = None,
        stopwords: set[str] | None = None,
        synonyms: dict[str, set[str]] | None = None,
        phrase_slop: int = 0,
    ) -> SearchResponse:
        """Search the artifact and return ranked document hits."""
        if limit < 0 or offset < 0:
            raise ValueError("limit and offset must be non-negative")
        if min_should_match is not None and min_should_match < 0:
            raise ValueError("min_should_match must be non-negative")
        if phrase_slop < 0:
            raise ValueError("phrase_slop must be non-negative")
        facet_keys = list(dict.fromkeys(facets or []))
        unsupported_facets = set(facet_keys) - {
            "language",
            "field_path",
            "form_type",
            "status",
        }
        if unsupported_facets:
            raise ValueError(f"unsupported facets: {sorted(unsupported_facets)}")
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
        remainder_tokens = tokenize(remainder)
        if stopwords:
            remainder_tokens = [
                token for token in remainder_tokens if token not in stopwords
            ]
        phrase_tokens = [
            token for phrase in phrases for token in tokenize(phrase)
        ]
        tokens = list(dict.fromkeys(remainder_tokens + phrase_tokens))
        if not tokens:
            return self._empty(query, mode, offset, limit, started, facet_keys)

        policy = replace(self.policy, expansion_depth=depth)
        query_terms = expand_query(
            self.index,
            tokens,
            mode=mode,
            expand=expand and mode == SearchMode.FUZZY and depth > 0,
            policy=policy,
            synonyms=synonyms,
        )
        if not query_terms:
            return self._empty(query, mode, offset, limit, started, facet_keys)

        unit_scores: dict[str, float] = defaultdict(float)
        unit_terms: dict[str, list[QueryTerm]] = defaultdict(list)
        unit_phrases: dict[str, list[str]] = defaultdict(list)
        document_token_matches: dict[str, set[str]] = defaultdict(set)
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
                boost = (
                    field_boosts.get(unit.path, 1.0)
                    if field_boosts
                    else 1.0
                )
                unit_scores[unit_id] += (
                    inverse_frequency
                    * bm25
                    * query_term.weight
                    * unit.weight
                    * boost
                )
                unit_terms[unit_id].append(query_term)
                if not query_term.source.startswith("concept:"):
                    document_token_matches[unit.document_id].add(query_term.source)

        if not unit_scores:
            return self._empty(query, mode, offset, limit, started, facet_keys)

        for unit_id in list(unit_scores):
            unit = units[unit_id]
            for phrase in phrases:
                phrase_words = tokenize(phrase)
                if self._phrase_matches(unit.tokens, phrase_words, phrase_slop):
                    unit_scores[unit_id] *= self.policy.phrase_boost
                    unit_phrases[unit_id].append(phrase)

        document_units: dict[str, list[str]] = defaultdict(list)
        for unit_id in unit_scores:
            document_units[units[unit_id].document_id].append(unit_id)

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
                    marker = f"~{phrase_slop}" if phrase_slop else ""
                    reasons.append(f"phrase{marker}:{phrase}")
            source_field = self.index.fields[field_id]
            snippet_text = _snippet(best.text, _unique(matched_terms))
            fields[field_id] = FieldMatch(
                field_id=field_id,
                path=source_field.path,
                language=best.language,
                text=source_field.text,
                score=round(score, 6),
                matched_terms=_unique(matched_terms),
                matched_forms=_unique(matched_forms),
                reasons=_unique(reasons),
                snippet=snippet_text,
                highlights=_highlights(snippet_text, _unique(matched_terms)),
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
            and (
                not min_should_match
                or len(document_token_matches.get(document_id, set()))
                >= min_should_match
            )
        ]
        ranked_documents.sort(key=lambda item: (-item[1], item[0]))
        facets_data: dict[str, dict[str, int]] = {key: {} for key in facet_keys}
        if "language" in facet_keys:
            facets_data["language"] = dict(
                Counter(
                    self.index.documents[document_id].language
                    for document_id, _ in ranked_documents
                )
            )
        if "field_path" in facet_keys:
            facets_data["field_path"] = dict(
                Counter(
                    field.path
                    for document_id, _ in ranked_documents
                    for field in document_fields[document_id]
                )
            )
        if "form_type" in facet_keys:
            facets_data["form_type"] = dict(
                Counter(
                    units[unit_id].form_type.value
                    for document_id, _ in ranked_documents
                    for unit_id in document_units[document_id]
                    if units[unit_id].kind == "form"
                    and units[unit_id].form_type is not None
                )
            )
        if "status" in facet_keys:
            facets_data["status"] = dict(
                Counter(
                    units[unit_id].status.value
                    for document_id, _ in ranked_documents
                    for unit_id in document_units[document_id]
                    if units[unit_id].kind == "form"
                    and units[unit_id].status is not None
                )
            )
        total = len(ranked_documents)
        next_offset = (
            offset + limit
            if limit > 0 and offset + limit < total
            else None
        )
        previous_offset = max(0, offset - limit) if offset > 0 else None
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
            facets=facets_data,
            next_offset=next_offset,
            previous_offset=previous_offset,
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
        facets: list[str] | None = None,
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
    def _phrase_matches(
        tokens: list[str], phrase: list[str], slop: int
    ) -> bool:
        if not phrase:
            return False
        for start, token in enumerate(tokens):
            if token != phrase[0]:
                continue
            position = start
            matched = True
            for expected in phrase[1:]:
                limit = min(len(tokens), position + slop + 2)
                next_position = next(
                    (
                        index
                        for index in range(position + 1, limit)
                        if tokens[index] == expected
                    ),
                    None,
                )
                if next_position is None:
                    matched = False
                    break
                position = next_position
            if matched:
                return True
        return False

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


def _highlights(snippet: str | None, terms: list[str]) -> list[Highlight]:
    if not snippet:
        return []
    lowered = snippet.casefold()
    spans: list[Highlight] = []
    for term in terms:
        start = 0
        while True:
            index = lowered.find(term.casefold(), start)
            if index < 0:
                break
            end = index + len(term)
            if not any(
                index < existing.end and end > existing.start for existing in spans
            ):
                spans.append(Highlight(term=term, start=index, end=end))
            start = end
    return sorted(spans, key=lambda item: (item.start, item.end))


def _bm25(frequency: int, unit: Unit, average_length: float) -> float:
    length_ratio = len(unit.tokens) / max(average_length, 1.0)
    denominator = frequency + BM25_K1 * (1.0 - BM25_B + BM25_B * length_ratio)
    return frequency * (BM25_K1 + 1.0) / denominator


def _unique(values) -> list[str]:
    return list(dict.fromkeys(values))


def _snippet(text: str, terms: list[str], max_chars: int = 180) -> str | None:
    clean = " ".join(text.split())
    if not clean:
        return None
    if len(clean) <= max_chars:
        return clean
    lowered = clean.casefold()
    for term in terms:
        index = lowered.find(term.casefold())
        if index >= 0:
            start = max(0, index - 70)
            end = min(len(clean), start + max_chars)
            prefix = "…" if start else ""
            suffix = "…" if end < len(clean) else ""
            return f"{prefix}{clean[start:end].strip()}{suffix}"
    return f"{clean[:max_chars].rstrip()}…"
