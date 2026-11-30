"""Export an artifact directory as a portable tar.gz bundle."""

from __future__ import annotations

import argparse
from pathlib import Path

from thesaurus import Artifact


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    with Artifact.open(args.artifact) as artifact:
        path = artifact.export_bundle(args.output, overwrite=args.overwrite)
    print(f"{path} ({Path(path).stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
