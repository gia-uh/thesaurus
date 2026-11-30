from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.search_fixture import build_search_artifact
from thesaurus import Artifact
from thesaurus.artifact import export_bundle, validate_artifact
from thesaurus.cli import main
from thesaurus.review import ReviewDecision, apply_reviews
from thesaurus.types import Status
from thesaurus_search import SearchClient


def decisions_for(source: Path) -> tuple[object, object, list[ReviewDecision]]:
    with Artifact.open(source) as artifact:
        forms = artifact.forms.all()
        approved = forms[0]
        rejected = forms[1]
    return (
        approved,
        rejected,
        [
            ReviewDecision(
                target_type="form",
                target_id=approved.id,
                status=Status.APPROVED,
                reviewer="alice",
                note="good",
            ),
            ReviewDecision(
                target_type="form",
                target_id=rejected.id,
                status=Status.REJECTED,
                reviewer="bob",
                note="off-topic",
            ),
        ],
    )


def test_apply_reviews_creates_a_new_artifact(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    approved, rejected, decisions = decisions_for(source)
    output = tmp_path / "reviewed"

    report = apply_reviews(source, decisions, output)

    assert report.valid
    assert report.applied == 2
    assert validate_artifact(output).valid

    with Artifact.open(source) as original:
        assert original.forms.get(approved.id).status == Status.PROPOSED
        assert original.forms.get(rejected.id).status == Status.PROPOSED

    with Artifact.open(output) as reviewed:
        assert reviewed.forms.get(approved.id).status == Status.APPROVED
        client = SearchClient(reviewed)
        approved_hits = client.search(
            approved.text, mode="exact", view="approved-only"
        )
        assert approved.document_id in {
            hit.document_id for hit in approved_hits.hits
        }
        assert rejected.id not in {
            form.id for form in reviewed.forms.filter(status=Status.APPROVED)
        }
        assert reviewed.forms.get(rejected.id).status == Status.REJECTED
        events = [event.event for event in reviewed.audit.all()]
        assert "review_approved" in events
        assert "review_rejected" in events


def test_review_bundle_source_and_cli(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    approved, _, decisions = decisions_for(source)
    bundle = tmp_path / "portable.tar.gz"
    export_bundle(source, bundle)
    decision_file = tmp_path / "reviews.json"
    decision_file.write_text(
        json.dumps([decision.model_dump(mode="json") for decision in decisions]),
        encoding="utf-8",
    )
    target = tmp_path / "from-bundle"

    assert (
        main(
            [
                "review",
                "--artifact",
                str(bundle),
                "--decisions",
                str(decision_file),
                "--output",
                str(target),
            ]
        )
        == 0
    )
    assert Artifact.open(target).forms.get(approved.id).status == Status.APPROVED


def test_review_rejects_unknown_ids_and_conflicts(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    with pytest.raises(ValueError, match="unknown form"):
        apply_reviews(
            source,
            [
                ReviewDecision(
                    target_type="form",
                    target_id="missing",
                    status=Status.APPROVED,
                )
            ],
            tmp_path / "unknown",
        )

    _, form, _ = decisions_for(source)
    with pytest.raises(ValueError, match="conflicting"):
        apply_reviews(
            source,
            [
                ReviewDecision(
                    target_type="form",
                    target_id=form.id,
                    status=Status.APPROVED,
                ),
                ReviewDecision(
                    target_type="form",
                    target_id=form.id,
                    status=Status.REJECTED,
                ),
            ],
            tmp_path / "conflict",
        )


def test_review_cannot_overwrite_its_source(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    _, form, _ = decisions_for(source)
    with pytest.raises(ValueError, match="different path"):
        apply_reviews(
            source,
            [
                ReviewDecision(
                    target_type="form",
                    target_id=form.id,
                    status=Status.APPROVED,
                )
            ],
            source,
            overwrite=True,
        )
