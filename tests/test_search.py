from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.search_fixture import build_search_artifact
from thesaurus.artifact import export_bundle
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


def test_search_client_closes_bundle_temporary_directory(
    artifact_path: Path, tmp_path: Path
) -> None:
    bundle = tmp_path / "search.tar.gz"
    export_bundle(artifact_path, bundle)
    with SearchClient.open(bundle) as client:
        temporary = client.artifact.path
        assert temporary.exists()
        assert client.search("robotica", mode="exact").total == 1
    assert not temporary.exists()


def test_field_boosts_snippets_facets_and_min_should_match(client: SearchClient) -> None:
    base = client.search("robotica", mode="exact")
    boosted = client.search(
        "robotica", mode="exact", field_boosts={"title": 5.0}
    )

    def field_score(response, document_id: str, path: str) -> float:
        hit = next(
            hit for hit in response.hits if hit.document_id == document_id
        )
        return next(field.score for field in hit.fields if field.path == path)

    assert field_score(boosted, "doc-1", "title") > field_score(
        base, "doc-1", "title"
    )
    assert any(field.snippet for hit in base.hits for field in hit.fields)

    facets = client.search(
        "drones",
        mode="exact",
        facets=["language", "field_path"],
    )
    assert facets.facets["language"]["es"] == 2
    assert facets.facets["language"]["en"] == 1
    assert facets.facets["field_path"]
    with pytest.raises(ValueError, match="unsupported facet"):
        client.search("drones", facets=["nope"])

    assert client.search(
        "robotica solar", mode="exact", min_should_match=2
    ).total == 0
    assert client.search(
        "robotica solar", mode="exact", min_should_match=1
    ).total >= 2


def test_stopwords_synonyms_slop_highlights_and_pagination(client: SearchClient) -> None:
    stopped = client.search(
        "drones para exteriores",
        mode="exact",
        stopwords={"para"},
    )
    assert all(term.term != "para" for term in stopped.query_terms)

    synonyms = client.search(
        "robots",
        mode="fuzzy",
        synonyms={"robots": {"drones"}},
    )
    assert any(term.reason == "synonym" for term in synonyms.query_terms)

    without_slop = client.search('"drones exteriores"', mode="exact")
    with_slop = client.search(
        '"drones exteriores"', mode="exact", phrase_slop=1
    )
    assert any(
        "phrase~1" in reason
        for hit in with_slop.hits
        for field in hit.fields
        for reason in field.reasons
    )
    assert not any(
        "phrase~" in reason
        for hit in without_slop.hits
        for field in hit.fields
        for reason in field.reasons
    )

    highlighted = client.search("drones", mode="exact")
    spans = [
        highlight
        for hit in highlighted.hits
        for field in hit.fields
        for highlight in field.highlights
    ]
    assert spans
    assert all(span.start < span.end for span in spans)

    facet = client.search(
        "drones",
        mode="exact",
        facets=["form_type", "status"],
    )
    assert facet.facets["form_type"]["term"] >= 1
    assert facet.facets["status"]["proposed"] >= 1

    page = client.search("drones", mode="exact", limit=1, offset=0)
    assert page.next_offset == 1
    assert page.previous_offset is None
    assert client.search("drones", mode="exact", limit=1, offset=1).previous_offset == 0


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


def test_cli_search_controls(
    artifact_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        search_main(
            [
                "query",
                "drones para exteriores",
                "--artifact",
                str(artifact_path),
                "--mode",
                "exact",
                "--stopword",
                "para",
                "--field-boost",
                "title=2",
                "--facet",
                "language",
                "--phrase-slop",
                "1",
                "--min-should-match",
                "1",
                "--json",
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["next_offset"] is None
    assert payload["facets"]["language"]
    assert all(term["term"] != "para" for term in payload["query_terms"])
    assert any(
        field["highlights"]
        for hit in payload["hits"]
        for field in hit["fields"]
    )
