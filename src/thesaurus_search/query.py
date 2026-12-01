"""Query expansion for exact, prefix, and fuzzy search."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass

from thesaurus_search.fuzzy import (
    candidate_pool,
    damerau_levenshtein,
    similarity,
)
from thesaurus_search.index import SearchIndex
from thesaurus_search.models import MatchReason, QueryTerm, SearchMode

PRIORITY = {
    MatchReason.EXACT: 4,
    MatchReason.PREFIX: 3,
    MatchReason.FUZZY: 2,
    MatchReason.EXPANSION: 1,
    MatchReason.SYNONYM: 1,
}


@dataclass(slots=True)
class SearchPolicy:
    """Tunable lexical matching parameters."""

    max_edits: int = 2
    min_similarity: float = 0.75
    max_prefix_terms: int = 6
    max_fuzzy_terms: int = 3
    max_expansions: int = 12
    expansion_depth: int = 1
    phrase_boost: float = 1.5


def expand_query(
    index: SearchIndex,
    tokens: list[str],
    *,
    mode: SearchMode,
    expand: bool,
    policy: SearchPolicy,
    synonyms: dict[str, set[str]] | None = None,
) -> list[QueryTerm]:
    """Turn query tokens into weighted index terms."""
    terms: dict[str, QueryTerm] = {}

    def add(term: QueryTerm) -> None:
        existing = terms.get(term.term)
        if existing is None:
            terms[term.term] = term
            return
        if (PRIORITY[term.reason], term.weight) > (
            PRIORITY[existing.reason],
            existing.weight,
        ):
            terms[term.term] = term

    for token in tokens:
        if token in index.postings:
            add(
                QueryTerm(
                    term=token,
                    weight=1.0,
                    reason=MatchReason.EXACT,
                    source=token,
                )
            )

        if mode in {SearchMode.FUZZY, SearchMode.PREFIX}:
            for term in _prefix_terms(index, token, policy.max_prefix_terms):
                add(
                    QueryTerm(
                        term=term,
                        weight=0.85,
                        reason=MatchReason.PREFIX,
                        source=token,
                    )
                )

        if mode == SearchMode.FUZZY:
            for term, distance, score in _fuzzy_terms(index, token, policy):
                add(
                    QueryTerm(
                        term=term,
                        weight=0.6 * score,
                        reason=MatchReason.FUZZY,
                        source=token,
                        edit_distance=distance,
                        similarity=round(score, 6),
                    )
                )

    if mode == SearchMode.FUZZY and synonyms:
        for token in tokens:
            for synonym in synonyms.get(token, set()):
                for term in _synonym_terms(synonym):
                    if term in index.postings:
                        add(
                            QueryTerm(
                                term=term,
                                weight=0.6,
                                reason=MatchReason.SYNONYM,
                                source=token,
                            )
                        )

    if mode == SearchMode.FUZZY and expand:
        for expansion in index.expansion_terms(
            tokens,
            depth=policy.expansion_depth,
            limit=policy.max_expansions,
        ):
            add(
                QueryTerm(
                    term=expansion.term,
                    weight=expansion.weight,
                    reason=MatchReason.EXPANSION,
                    source=f"concept:{expansion.source}",
                    concept_id=expansion.concept_id,
                )
            )

    return sorted(terms.values(), key=lambda term: (-term.weight, term.term))


def _synonym_terms(value: str) -> list[str]:
    from thesaurus_search.text import tokenize

    return tokenize(value)


def _prefix_terms(index: SearchIndex, token: str, limit: int) -> list[str]:
    if len(token) < 3:
        return []
    vocabulary = index.vocabulary
    position = bisect_left(vocabulary, token)
    candidates: list[str] = []
    while position < len(vocabulary) and vocabulary[position].startswith(token):
        term = vocabulary[position]
        if term != token:
            candidates.append(term)
            if len(candidates) >= 200:
                break
        position += 1
    candidates.sort(key=lambda term: (len(term), -index.term_df.get(term, 0), term))
    return candidates[:limit]


def _fuzzy_terms(
    index: SearchIndex, token: str, policy: SearchPolicy
) -> list[tuple[str, int, float]]:
    if len(token) < 5 or any(character.isdigit() for character in token):
        return []
    allowed = 1 if len(token) <= 7 else 2
    allowed = min(allowed, policy.max_edits)
    if allowed <= 0:
        return []

    results: list[tuple[str, int, float]] = []
    for term in candidate_pool(index.trigram_index, token):
        if term.startswith(token):
            continue
        distance = damerau_levenshtein(token, term, allowed)
        if distance > allowed:
            continue
        score = similarity(token, term, distance)
        if score < policy.min_similarity:
            continue
        results.append((term, distance, score))
    results.sort(key=lambda item: (item[1], -item[2], -index.term_df.get(item[0], 0), item[0]))
    # When a one-edit correction exists, two-edit candidates are usually noise.
    if any(distance == 1 for _, distance, _ in results):
        results = [item for item in results if item[1] == 1]
    return results[: policy.max_fuzzy_terms]
