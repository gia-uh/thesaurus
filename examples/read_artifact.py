"""Read an artifact or portable bundle and print a small summary."""

from __future__ import annotations

import argparse
import json

from thesaurus import Artifact


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact", required=True, help="Artifact directory or .tar.gz bundle.")
    parser.add_argument("--document", help="Print a document bundle instead.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    with Artifact.open(args.artifact) as artifact:
        print(
            json.dumps(
                {
                    "artifact_id": artifact.artifact_id,
                    "origin": str(artifact.origin),
                    "languages": artifact.manifest.languages.model_dump(mode="json"),
                    "counts": artifact.manifest.counts,
                    "warnings": artifact.manifest.warnings,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        if args.document:
            bundle = artifact.bundle(args.document)
            if bundle is None:
                print(f"document not found: {args.document}")
                return 1
            print(
                json.dumps(
                    bundle.model_dump(mode="json"),
                    ensure_ascii=False,
                    indent=2,
                )
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
