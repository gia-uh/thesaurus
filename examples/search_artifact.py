"""Search an artifact from Python."""

from __future__ import annotations

import argparse

from thesaurus import Artifact
from thesaurus_search import SearchClient


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact", required=True, help="Artifact directory or .tar.gz bundle.")
    parser.add_argument("query")
    parser.add_argument("--mode", choices=["fuzzy", "prefix", "exact"], default="fuzzy")
    parser.add_argument("--language")
    parser.add_argument("--limit", type=int, default=5)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    with Artifact.open(args.artifact) as artifact:
        response = SearchClient(artifact).search(
            args.query,
            mode=args.mode,
            language=args.language,
            limit=args.limit,
        )
        print(response.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
