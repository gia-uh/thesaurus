from __future__ import annotations

import json
from pathlib import Path

from thesaurus import Artifact
from thesaurus.types import Status
from thesaurus_search import SearchClient

ROOT = Path(__file__).parent / "conformance"


def test_python_js_conformance_cases() -> None:
    cases = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))
    with Artifact.open(ROOT / "artifact.tar.gz") as artifact:
        client = SearchClient(artifact)
        for case in cases:
            options = {
                "mode": case.get("mode", "fuzzy"),
                "language": case.get("language"),
                "view": case.get("view"),
                "limit": case.get("limit", 10),
                "offset": case.get("offset", 0),
            }
            if "statuses" in case:
                options["statuses"] = {Status(status) for status in case["statuses"]}
            response = client.search(case["query"], **options)
            ids = [hit.document_id for hit in response.hits]
            expected = case.get("expected", [])
            match = case.get("match", "equals")
            if match == "equals":
                assert ids == expected, (case["id"], ids, expected)
            elif match == "contains":
                assert all(item in ids for item in expected), (case["id"], ids, expected)
            elif match == "excludes":
                assert all(item not in ids for item in expected), (case["id"], ids, expected)
            elif match == "count":
                assert response.total == case["expected_total"], (case["id"], response.total)
                assert len(ids) == case["expected_count"], (case["id"], ids)
            else:
                raise AssertionError(f"unknown match mode: {match}")
