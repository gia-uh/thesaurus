"""Compile an artifact from a YAML configuration."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from thesaurus import Compiler, load_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True, help="Execution config.")
    parser.add_argument("--output", help="Artifact directory override.")
    parser.add_argument("--no-cache", action="store_true")
    return parser.parse_args()


async def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    if args.output:
        config.output.path = Path(args.output)
    if args.no_cache:
        config.cache.enabled = False

    def progress(event) -> None:
        print(f"[{event.phase}] {event.progress:5.1%} {event.message}")

    result = await Compiler(config).build(progress=progress)
    print(
        json.dumps(
            {
                "artifact_id": result.artifact_id,
                "path": str(result.path),
                "counts": result.counts,
                "cache": result.cache.model_dump() if result.cache else None,
                "warnings": result.warnings,
                "duration_ms": result.duration_ms,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
