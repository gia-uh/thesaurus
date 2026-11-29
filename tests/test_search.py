from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.search_fixture import build_search_artifact
from thesaurus.types import Status
from thesaurus_search import MatchReason, SearchClient, SearchMode
from thesaurus_search.cli import main as search_main


@pytest.fixture
def artifact_path(tmp_path: Path) -> Path:
    return build_search_artifact(tmp_path)


@pytest.fixture
def client(artifact_path: Path) -> SearchClient:
    return SearchClient.open(artifact_path)


def test_fuzzy_is_the_default_mode(client: SearchClient) -> None:
    response = client.search("robtóica")

    assert response.mode == SearchMode.FUZZY
    assert response.total >= 1
    assert response.hits[0].document_id == "doc-1"
    assert any(term.reason == MatchReason.FUZZY for term in response.query_terms)
    fuzzy = next(term for term in response.query_terms if term.reason == MatchReason.FUZZY)
    assert fuzzy.edit_distance == 1
    assert fuzzy.term == "robotica"


def test_exact_mode_requires_explicit_typo_free_tokens(client: SearchClient) -> None:
    assert client.search("robtóica", mode="exact").total == 0

    response = client.search("robotica", mode="exact")
    assert [hit.document_id for hit in response.hits] == ["doc-1"]
    assert all(term.reason == MatchReason.EXACT for term in response.query_terms)


def test_prefix_mode_matches_partial_words_without_typos(client: SearchClient) -> None:
    response = client.search("pabell", mode="prefix")

    assert [hit.document_id for hit in response.hits] == ["doc-1"]
    assert any(term.reason == MatchReason.PREFIX for term in response.query_terms)
    assert client.search("pabell", mode="exact").total == 0
    assert client.search("robtóica", mode="prefix").total == 0


def test_fuzzy_mode_expands_concepts_and_exact_does_not(client: SearchClient) -> None:
    fuzzy = client.search("robotica")
    exact = client.search("robotica", mode="exact")

    assert any(term.reason == MatchReason.EXPANSION for term in fuzzy.query_terms)
    assert "doc-3" in {hit.document_id for hit in fuzzy.hits}
    assert "doc-3" not in {hit.document_id for hit in exact.hits}

    without_expansion = client.search("robotica", expand=False)
    assert "doc-3" not in {hit.document_id for hit in without_expansion.hits}


def test_phrase_queries_get_a_boost(client: SearchClient) -> None:
    response = client.search('"energia solar"', mode="exact")

    assert response.hits[0].document_id == "doc-2"
    assert any(
        "phrase:energia solar" in field.reasons
        for field in response.hits[0].fields
    )


def test_language_and_view_filters(client: SearchClient) -> None:
    assert client.search("robotics", mode="exact", language="en").hits[0].document_id == "doc-4"
    assert client.search("robotics", mode="exact", language="es").total == 0
    assert client.search("robotics", mode="exact", view="default").total == 1
    assert client.search("robotics", mode="exact", view="es-only").total == 0


def test_status_filters_and_rejected_forms(client: SearchClient) -> None:
    assert client.search("rechazado", mode="exact").total == 0
    rejected = client.search("rechazado", mode="exact", statuses={Status.REJECTED})
    assert [hit.document_id for hit in rejected.hits] == ["doc-2"]
    assert client.search("rechazado", mode="exact", view="approved-only").total == 0


def test_pagination_and_stats(client: SearchClient) -> None:
    response = client.search("drones", mode="exact", limit=1, offset=1)

    assert response.total == 3
    assert len(response.hits) == 1
    assert response.index.documents == 4
    assert response.index.fields == 8
    assert response.index.terms > 0


def test_cli_query_and_stats(
    artifact_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        search_main(
            ["query", "robtóica", "--artifact", str(artifact_path), "--json"]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "fuzzy"
    assert payload["hits"][0]["document_id"] == "doc-1"

    assert (
        search_main(
            [
                "query",
                "robotica",
                "--artifact",
                str(artifact_path),
                "--mode",
                "exact",
            ]
        )
        == 0
    )
    human = capsys.readouterr().out
    assert "doc-1" in human

    assert search_main(["stats", "--artifact", str(artifact_path), "--json"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["documents"] == 4
