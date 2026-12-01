"""Command-line interface for the lexical search runtime."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from thesaurus.normalize import normalize
from thesaurus.types import Status
from thesaurus_search.client import SearchClient


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thesaurus-search")
    subparsers = parser.add_subparsers(dest="command", required=True)

    query = subparsers.add_parser("query", help="Search one artifact.")
    query.add_argument("text", help="Query text. Quote phrases for exact phrase boosts.")
    query.add_argument("--artifact", required=True, help="Artifact directory.")
    query.add_argument(
        "--mode",
        choices=["fuzzy", "prefix", "exact"],
        default="fuzzy",
        help="Search mode. Defaults to fuzzy.",
    )
    query.add_argument("--language", help="Restrict results to one language.")
    query.add_argument("--limit", type=int, default=10)
    query.add_argument("--offset", type=int, default=0)
    query.add_argument("--view", help="Apply a view from the artifact.")
    query.add_argument(
        "--status",
        action="append",
        choices=["proposed", "approved", "rejected"],
        help="Allow a review status; repeat for several.",
    )
    query.add_argument(
        "--expand",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Expand fuzzy queries through concepts and relations.",
    )
    query.add_argument(
        "--stopword",
        action="append",
        default=[],
        help="Remove a query token; repeatable.",
    )
    query.add_argument(
        "--synonym",
        action="append",
        default=[],
        help="Add TOKEN=SYNONYM; repeatable.",
    )
    query.add_argument(
        "--phrase-slop",
        type=int,
        default=0,
        help="Maximum extra tokens between phrase tokens.",
    )
    query.add_argument(
        "--field-boost",
        action="append",
        default=[],
        help="Add PATH=WEIGHT; repeatable.",
    )
    query.add_argument(
        "--facet",
        action="append",
        choices=["language", "field_path", "form_type", "status"],
        default=[],
        help="Facet to include; repeatable.",
    )
    query.add_argument(
        "--min-should-match",
        type=int,
        help="Minimum distinct query tokens that must match.",
    )
    query.add_argument("--json", action="store_true", help="Print the full JSON response.")

    stats = subparsers.add_parser("stats", help="Show index size.")
    stats.add_argument("--artifact", required=True, help="Artifact directory.")
    stats.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)

    try:
        client = SearchClient.open(args.artifact)
        if args.command == "stats":
            payload = client.stats.model_dump(mode="json")
            if args.json:
                print(json.dumps(payload, indent=2))
            else:
                print(
                    f"{payload['documents']} documents, {payload['fields']} fields, "
                    f"{payload['forms']} forms, {payload['units']} units, "
                    f"{payload['terms']} terms"
                )
            return 0

        statuses = {Status(status) for status in args.status} if args.status else None
        synonyms: dict[str, set[str]] = {}
        for value in args.synonym:
            token, separator, synonym = value.partition("=")
            if not separator or not token.strip() or not synonym.strip():
                raise ValueError(f"invalid synonym: {value}")
            synonyms.setdefault(normalize(token), set()).add(synonym)
        field_boosts: dict[str, float] = {}
        for value in args.field_boost:
            path, separator, weight = value.partition("=")
            if not separator or not path.strip():
                raise ValueError(f"invalid field boost: {value}")
            boost = float(weight)
            if boost <= 0:
                raise ValueError("field boosts must be positive")
            field_boosts[path] = boost
        response = client.search(
            args.text,
            mode=args.mode,
            language=args.language,
            limit=args.limit,
            offset=args.offset,
            view=args.view,
            statuses=statuses,
            expand=args.expand,
            field_boosts=field_boosts or None,
            facets=args.facet or None,
            min_should_match=args.min_should_match,
            stopwords={normalize(word) for word in args.stopword} or None,
            synonyms=synonyms or None,
            phrase_slop=args.phrase_slop,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(response.model_dump_json(indent=2))
        return 0

    print(
        f"{response.total} result(s) in {response.took_ms:.1f} ms "
        f"(mode={response.mode}, shown={len(response.hits)})"
    )
    for position, hit in enumerate(response.hits, start=response.offset + 1):
        print(f"{position}. {hit.document_id}  score={hit.score:.4f}  lang={hit.language}")
        for field in hit.fields[:3]:
            print(f"   {field.path}: {_short(field.text)}")
            if field.reasons:
                print(f"      matches: {', '.join(field.reasons[:6])}")
    if response.query_terms:
        terms = ", ".join(
            f"{term.term}({term.reason}{_distance(term)})"
            for term in response.query_terms[:12]
        )
        print(f"query terms: {terms}")
    return 0


def _short(text: str, limit: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


def _distance(term) -> str:
    return f",d={term.edit_distance}" if term.edit_distance is not None else ""


if __name__ == "__main__":
    raise SystemExit(main())
