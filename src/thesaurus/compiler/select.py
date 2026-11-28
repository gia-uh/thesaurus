"""Candidate scoring, Pareto filtering, and diversity selection."""

from __future__ import annotations

import math
from dataclasses import dataclass

from thesaurus.config import ThresholdConfig
from thesaurus.types import ThresholdMode


def cosine(left: list[float], right: list[float]) -> float:
    """Cosine similarity with a zero-vector guard."""
    if len(left) != len(right):
        raise ValueError("vectors must have the same dimension")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    norm_left = math.sqrt(sum(a * a for a in left))
    norm_right = math.sqrt(sum(b * b for b in right))
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return dot / (norm_left * norm_right)


def quantile(values: list[float], percentile: float) -> float:
    """Linear-interpolated quantile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * min(max(percentile, 0.0), 1.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def resolve_threshold(
    similarities: list[float], config: ThresholdConfig | None, wanted: int
) -> float | None:
    """Resolve a similarity cutoff for one form type."""
    if config is None or not similarities:
        return None
    if config.mode == ThresholdMode.ABSOLUTE:
        return config.absolute
    if config.mode == ThresholdMode.RELATIVE:
        return quantile(similarities, config.percentile)

    threshold = config.absolute
    while threshold > config.floor:
        if sum(value >= threshold for value in similarities) >= wanted:
            break
        threshold = max(config.floor, threshold - config.step)
    return threshold


def pareto_front(
    similarities: list[float], vectors: list[list[float]], indices: list[int]
) -> list[int]:
    """Keep candidates not dominated on (similarity, novelty)."""
    novelty: dict[int, float] = {}
    for index in indices:
        distances = [
            1.0 - cosine(vectors[index], vectors[other])
            for other in indices
            if other != index
        ]
        novelty[index] = max(distances) if distances else 1.0

    front: list[int] = []
    for index in indices:
        dominated = any(
            other != index
            and similarities[other] >= similarities[index]
            and novelty[other] >= novelty[index]
            and (
                similarities[other] > similarities[index]
                or novelty[other] > novelty[index]
            )
            for other in indices
        )
        if not dominated:
            front.append(index)
    return front or list(indices)


@dataclass(slots=True)
class Pick:
    """One candidate chosen from the candidate vector."""

    index: int
    similarity: float
    diversity: float | None
    rank: int


def greedy_max_min(
    similarities: list[float],
    vectors: list[list[float]],
    indices: list[int],
    count: int,
) -> list[Pick]:
    """Pick a relevant, diverse subset with a greedy max-min rule."""
    if count <= 0 or not indices:
        return []

    remaining = list(indices)
    first = max(remaining, key=lambda index: (similarities[index], -index))
    remaining.remove(first)
    picks = [Pick(first, similarities[first], 1.0, 1)]
    chosen = [vectors[first]]

    while remaining and len(picks) < count:
        def rank(index: int) -> tuple[float, float]:
            minimum = min(1.0 - cosine(vectors[index], vector) for vector in chosen)
            return (0.7 * minimum + 0.3 * similarities[index], similarities[index])

        best = max(remaining, key=rank)
        minimum = min(1.0 - cosine(vectors[best], vector) for vector in chosen)
        picks.append(Pick(best, similarities[best], minimum, len(picks) + 1))
        remaining.remove(best)
        chosen.append(vectors[best])

    for index in sorted(remaining, key=lambda item: (-similarities[item], item)):
        if len(picks) >= count:
            break
        picks.append(Pick(index, similarities[index], None, len(picks) + 1))
    return picks


def select_diverse(
    similarities: list[float],
    vectors: list[list[float]],
    config: ThresholdConfig | None,
    count: int,
) -> tuple[list[Pick], float | None]:
    """Filter by threshold, keep the Pareto front, then select greedily."""
    if count <= 0 or not similarities:
        return [], None
    threshold = resolve_threshold(similarities, config, count)
    if threshold is None:
        indices = list(range(len(similarities)))
    else:
        indices = [index for index, value in enumerate(similarities) if value >= threshold]
    if not indices:
        indices = sorted(range(len(similarities)), key=lambda index: -similarities[index])[
            :count
        ]
    front = pareto_front(similarities, vectors, indices)
    picks = greedy_max_min(similarities, vectors, front, count)
    if len(picks) < count:
        chosen = {pick.index for pick in picks}
        extra = greedy_max_min(
            similarities,
            vectors,
            [index for index in indices if index not in chosen],
            count - len(picks),
        )
        offset = len(picks)
        picks.extend(
            Pick(pick.index, pick.similarity, pick.diversity, offset + pick.rank)
            for pick in extra
        )
    return picks, threshold


def rank_by_similarity(
    similarities: list[float], config: ThresholdConfig | None, count: int
) -> tuple[list[Pick], float | None]:
    """Rank candidates by relevance without diversity."""
    if count <= 0 or not similarities:
        return [], None
    threshold = resolve_threshold(similarities, config, count) if config else None
    indices = list(range(len(similarities)))
    if threshold is not None:
        passing = [index for index in indices if similarities[index] >= threshold]
        if passing:
            indices = passing
    ordered = sorted(indices, key=lambda index: (-similarities[index], index))[:count]
    picks = [
        Pick(index, similarities[index], None, rank)
        for rank, index in enumerate(ordered, 1)
    ]
    return picks, threshold
