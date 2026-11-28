"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence

from thesaurus import __version__
from thesaurus.adapters.registry import AdapterRegistry
from thesaurus.config import load_config


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="thesaurus")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect = subparsers.add_parser(
        "inspect",
        help="Read a corpus and print canonical records.",
    )
    inspect.add_argument("--config", required=True, help="Path to the execution config.")
    inspect.add_argument("--limit", type=int, default=10, help="Maximum records to print.")

    args = parser.parse_args(argv)

    if args.command == "inspect":
        config = load_config(args.config)
        adapter = AdapterRegistry().get(config)
        for index, record in enumerate(adapter.read(config)):
            if index >= args.limit:
                break
            print(json.dumps(record.model_dump(mode="json"), ensure_ascii=False))
        return 0

    return 1
