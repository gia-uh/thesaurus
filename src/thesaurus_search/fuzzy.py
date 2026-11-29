"""Bounded edit distance and trigram helpers for fuzzy matching."""

from __future__ import annotations

from collections import Counter


def trigrams(term: str) -> set[str]:
    """Return padded character trigrams for a term."""
    padded = f"^{term}$"
    return {padded[index : index + 3] for index in range(len(padded) - 2)}


def damerau_levenshtein(left: str, right: str, max_distance: int = 2) -> int:
    """Optimal string alignment distance, bounded by ``max_distance``.

    Returns ``max_distance + 1`` when the distance exceeds the bound.
    """
    if left == right:
        return 0
    if abs(len(left) - len(right)) > max_distance:
        return max_distance + 1
    if not left:
        return len(right) if len(right) <= max_distance else max_distance + 1
    if not right:
        return len(left) if len(left) <= max_distance else max_distance + 1

    bound = max_distance + 1
    columns = len(right) + 1
    previous_previous = [bound] * columns
    previous = [bound] * columns
    for index in range(min(len(right), max_distance) + 1):
        previous[index] = index

    for row in range(1, len(left) + 1):
        current = [bound] * columns
        current[0] = row
        start = max(1, row - max_distance)
        end = min(len(right), row + max_distance)
        row_min = current[0] if row <= max_distance else bound
        for column in range(start, end + 1):
            cost = 0 if left[row - 1] == right[column - 1] else 1
            value = min(
                previous[column] + 1,
                current[column - 1] + 1,
                previous[column - 1] + cost,
            )
            if (
                row > 1
                and column > 1
                and left[row - 1] == right[column - 2]
                and left[row - 2] == right[column - 1]
            ):
                value = min(value, previous_previous[column - 2] + 1)
            current[column] = value
            row_min = min(row_min, value)
        if row_min > max_distance:
            return bound
        previous_previous, previous = previous, current
    return previous[len(right)]


def similarity(left: str, right: str, distance: int) -> float:
    """Convert an edit distance to a 0..1 similarity."""
    longest = max(len(left), len(right), 1)
    return max(0.0, 1.0 - distance / longest)


def candidate_pool(
    trigram_index: dict[str, list[str]], token: str, limit: int = 50
) -> list[str]:
    """Rank vocabulary terms by shared trigrams with the query token."""
    counts: Counter[str] = Counter()
    for trigram in trigrams(token):
        for term in trigram_index.get(trigram, ()):
            counts[term] += 1
    if not counts:
        return []
    minimum = max(1, len(trigrams(token)) // 3)
    ranked = [
        (count, term)
        for term, count in counts.items()
        if count >= minimum and term != token
    ]
    ranked.sort(key=lambda item: (-item[0], len(item[1]), item[1]))
    return [term for _, term in ranked[:limit]]
