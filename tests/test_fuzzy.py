from __future__ import annotations

from thesaurus_search.fuzzy import (
    candidate_pool,
    damerau_levenshtein,
    similarity,
    trigrams,
)


def test_damerau_levenshtein_handles_typos() -> None:
    assert damerau_levenshtein("robotica", "robtoica", 1) == 1
    assert damerau_levenshtein("drones", "drons", 1) == 1
    assert damerau_levenshtein("pabellon", "pabellno", 1) == 1
    assert damerau_levenshtein("robotica", "robotica", 2) == 0
    assert damerau_levenshtein("abc", "xyz", 2) == 3
    assert damerau_levenshtein("", "abc", 2) == 3


def test_padded_trigrams() -> None:
    grams = trigrams("robot")
    assert "^ro" in grams
    assert "obo" in grams
    assert "ot$" in grams
    assert len(grams) == 5


def test_similarity_is_bounded() -> None:
    assert similarity("robotica", "robtoica", 1) == 0.875
    assert similarity("a", "b", 2) == 0.0


def test_candidate_pool_filters_by_shared_trigrams() -> None:
    index = {
        "^ro": ["robotica", "robots"],
        "rob": ["robotica", "robots"],
        "obo": ["robotica"],
        "bot": ["robotica", "robots"],
        "oti": ["robotica"],
        "tic": ["robotica"],
        "ica": ["robotica"],
        "^dr": ["drones"],
        "dro": ["drones"],
        "ron": ["drones"],
        "one": ["drones"],
        "nes": ["drones"],
    }
    candidates = candidate_pool(index, "robotica")
    assert candidates[0] in {"robotica", "robots"}
    assert "drones" not in candidates
