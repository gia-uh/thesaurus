"""Command-line entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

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

    validate = subparsers.add_parser(
        "validate",
        help="Validate a compiled artifact.",
    )
    validate.add_argument("--artifact", required=True, help="Artifact directory.")
    validate.add_argument("--json", action="store_true", help="Print the full report.")

    export = subparsers.add_parser(
        "export",
        help="Export an artifact as a portable tar.gz bundle.",
    )
    export.add_argument("--artifact", required=True, help="Artifact directory.")
    export.add_argument("--output", required=True, help="Bundle file to create.")
    export.add_argument("--overwrite", action="store_true")
    export.add_argument("--no-validate", action="store_true")

    extract = subparsers.add_parser(
        "extract",
        help="Extract an artifact bundle into a directory.",
    )
    extract.add_argument("--bundle", required=True, help="Artifact tar.gz bundle.")
    extract.add_argument(
        "--output", required=True, help="Directory where the artifact will be created."
    )
    extract.add_argument("--overwrite", action="store_true")
    extract.add_argument("--no-validate", action="store_true")

    review = subparsers.add_parser(
        "review",
        help="Apply review decisions and create a new artifact.",
    )
    review.add_argument("--artifact", required=True, help="Source artifact or bundle.")
    review.add_argument("--decisions", required=True, help="JSON review decision list.")
    review.add_argument("--output", required=True, help="Reviewed artifact directory.")
    review.add_argument("--overwrite", action="store_true")
    review.add_argument("--json", action="store_true", help="Print the full report.")

    build = subparsers.add_parser("build", help="Compile a corpus into an artifact.")
    build.add_argument("--config", required=True, help="Path to the execution config.")
    build.add_argument("--output", help="Override the artifact directory.")
    build.add_argument("--artifact-id", help="Override the artifact id.")
    build.add_argument("--overwrite", action="store_true", help="Replace an existing artifact.")
    build.add_argument(
        "--forms-paraphrases", type=int, help="Override forms.paraphrases; 0 disables it."
    )
    build.add_argument(
        "--forms-queries", type=int, help="Override forms.queries; 0 disables it."
    )
    build.add_argument(
        "--forms-terms", type=int, help="Override forms.terms; 0 disables it."
    )
    build.add_argument(
        "--forms-answer", type=int, help="Override forms.answer; 0 disables it."
    )
    build.add_argument(
        "--concepts",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable concept generation.",
    )
    build.add_argument(
        "--relations",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable relation generation; requires concepts.",
    )
    cache_group = build.add_mutually_exclusive_group()
    cache_group.add_argument("--cache-dir", help="Directory for the incremental cache.")
    cache_group.add_argument(
        "--no-cache", action="store_true", help="Disable the incremental cache."
    )
    build.add_argument("--serve", action="store_true", help="Serve the artifact after building.")
    build.add_argument("--host", default="127.0.0.1", help="Artifact API host.")
    build.add_argument("--port", type=int, default=8000, help="Artifact API port.")
    build.add_argument(
        "--token-env",
        default="THESAURUS_ARTIFACT_TOKEN",
        help="Environment variable holding the Artifact API token.",
    )
    build.add_argument("--quiet", action="store_true", help="Suppress progress output.")

    build_api = subparsers.add_parser(
        "build-api", help="Start the Build API (artifact generation over HTTP)."
    )
    build_api.add_argument("--output", default="artifacts", help="Artifact root directory.")
    build_api.add_argument("--host", default="127.0.0.1")
    build_api.add_argument("--port", type=int, default=8001)
    build_api.add_argument("--max-concurrent-builds", type=int, default=1)
    build_api.add_argument("--temp-root", help="Directory for uploaded configs and corpora.")
    build_api.add_argument(
        "--token-env",
        default="THESAURUS_BUILD_TOKEN",
        help="Environment variable holding the Build API token.",
    )
    build_api.add_argument("--artifact-host", default="127.0.0.1")
    build_api.add_argument(
        "--artifact-port",
        type=int,
        default=0,
        help="Port for launched Artifact APIs; 0 picks a free port.",
    )
    build_api.add_argument(
        "--artifact-token-env",
        default="THESAURUS_ARTIFACT_TOKEN",
        help="Environment variable holding the launched Artifact API token.",
    )

    artifact_api = subparsers.add_parser(
        "artifact-api", help="Start the read-only Artifact API."
    )
    artifact_api.add_argument("--scan", help="Root containing artifact directories.")
    artifact_api.add_argument(
        "--artifact",
        action="append",
        default=[],
        help="Artifact directory to mount; repeat for several.",
    )
    artifact_api.add_argument("--host", default="127.0.0.1")
    artifact_api.add_argument("--port", type=int, default=8000)
    artifact_api.add_argument(
        "--token-env",
        default="THESAURUS_ARTIFACT_TOKEN",
        help="Environment variable holding the Artifact API token.",
    )

    args = parser.parse_args(argv)

    if args.command == "inspect":
        return _inspect(args)
    if args.command == "validate":
        return _validate(args)
    if args.command == "export":
        return _export(args)
    if args.command == "extract":
        return _extract(args)
    if args.command == "review":
        return _review(args)
    if args.command == "build":
        return _build(args)
    if args.command == "build-api":
        return _build_api(args)
    if args.command == "artifact-api":
        return _artifact_api(args)
    return 1


def _inspect(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
        adapter = AdapterRegistry().get(config)
        for index, record in enumerate(adapter.read(config)):
            if index >= args.limit:
                break
            print(json.dumps(record.model_dump(mode="json"), ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _validate(args: argparse.Namespace) -> int:
    from thesaurus.artifact.validate import validate_artifact

    try:
        report = validate_artifact(args.artifact)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        state = "valid" if report.valid else "invalid"
        print(f"{report.path}: {state}")
        print(f"counts: {report.counts}")
        for issue in report.issues:
            print(f"[{issue.level}] {issue.code}: {issue.message}")
    return 0 if report.valid else 1


def _export(args: argparse.Namespace) -> int:
    from thesaurus.artifact.bundle import export_bundle

    try:
        path = export_bundle(
            args.artifact,
            args.output,
            overwrite=args.overwrite,
            validate=not args.no_validate,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {"bundle": str(path), "bytes": path.stat().st_size},
            ensure_ascii=False,
        )
    )
    return 0


def _extract(args: argparse.Namespace) -> int:
    from thesaurus.artifact.bundle import extract_bundle

    try:
        path = extract_bundle(
            args.bundle,
            args.output,
            overwrite=args.overwrite,
            validate=not args.no_validate,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {"artifact": str(path)},
            ensure_ascii=False,
        )
    )
    return 0


def _review(args: argparse.Namespace) -> int:
    from thesaurus.review import apply_reviews, load_decisions

    try:
        decisions = load_decisions(args.decisions)
        report = apply_reviews(
            args.artifact,
            decisions,
            args.output,
            overwrite=args.overwrite,
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print(
            f"reviewed {report.applied} record(s) -> {report.output} "
            f"({report.counts})"
        )
    return 0


def _build(args: argparse.Namespace) -> int:
    from thesaurus.compiler import Compiler

    try:
        config = load_config(args.config)
        if args.output:
            config.output.path = Path(args.output)
        if args.artifact_id:
            config.output.artifact_id = args.artifact_id
        if args.overwrite:
            config.output.overwrite = True
        for name in ("paraphrases", "queries", "terms", "answer"):
            value = getattr(args, f"forms_{name}")
            if value is not None:
                setattr(config.forms, name, value)
        if args.concepts is not None:
            config.generation.concepts = args.concepts
        if args.relations is not None:
            config.generation.relations = args.relations
        elif args.concepts is False:
            config.generation.relations = False
        if config.generation.relations and not config.generation.concepts:
            print(
                "error: relations require concepts; use --no-relations or --concepts",
                file=sys.stderr,
            )
            return 1
        if args.no_cache:
            config.cache.enabled = False
        elif args.cache_dir:
            config.cache.enabled = True
            config.cache.path = Path(args.cache_dir)

        def progress(event) -> None:
            if not args.quiet:
                print(
                    f"[{event.phase}] {event.progress:5.1%} {event.message}",
                    file=sys.stderr,
                )

        result = asyncio.run(Compiler(config).build(progress=progress))
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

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
    if args.serve:
        return _serve_artifact(
            paths=[result.path],
            host=args.host,
            port=args.port,
            token=os.getenv(args.token_env),
        )
    return 0


def _build_api(args: argparse.Namespace) -> int:
    try:
        from thesaurus.api.build.app import BuildSettings, create_build_app
    except ImportError as exc:
        _api_extra_error(exc)
        return 1

    try:
        settings = BuildSettings(
            output_root=Path(args.output),
            token=os.getenv(args.token_env),
            temp_root=Path(args.temp_root) if args.temp_root else None,
            max_concurrent_builds=args.max_concurrent_builds,
            artifact_api_host=args.artifact_host,
            artifact_api_token=os.getenv(args.artifact_token_env),
            artifact_api_port=args.artifact_port,
        )
        app = create_build_app(settings)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def _artifact_api(args: argparse.Namespace) -> int:
    try:
        from thesaurus.api.serve.app import create_serve_app
    except ImportError as exc:
        _api_extra_error(exc)
        return 1

    paths = [Path(item) for item in args.artifact]
    if args.scan:
        paths.append(Path(args.scan))
    if not paths:
        print("error: provide --scan or at least one --artifact", file=sys.stderr)
        return 1

    try:
        app = create_serve_app(
            artifacts=paths,
            token=os.getenv(args.token_env),
        )
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 1

    store = app.state.store

    if hasattr(signal, "SIGHUP"):
        def reload(_signal, _frame) -> None:
            try:
                store.reload()
                print("artifact store reloaded", file=sys.stderr)
            except Exception as exc:  # noqa: BLE001 - signal handler boundary
                print(f"reload failed: {exc}", file=sys.stderr)

        signal.signal(signal.SIGHUP, reload)

    return _run_http(app, host=args.host, port=args.port)


def _serve_artifact(
    *, paths: list[Path], host: str, port: int, token: str | None
) -> int:
    try:
        from thesaurus.api.serve.app import create_serve_app
    except ImportError as exc:
        _api_extra_error(exc)
        return 1

    app = create_serve_app(artifacts=paths, token=token)
    return _run_http(app, host=host, port=port)


def _api_extra_error(exc: ImportError) -> None:
    print(
        f"error: the API extra is required ({exc}); run: uv sync --extra api",
        file=sys.stderr,
    )


def _run_http(app, *, host: str, port: int) -> int:
    try:
        import uvicorn
    except ImportError as exc:
        _api_extra_error(exc)
        return 1

    print(f"Artifact API: http://{host}:{port}", file=sys.stderr)
    uvicorn.run(app, host=host, port=port, log_level="info")
    return 0
