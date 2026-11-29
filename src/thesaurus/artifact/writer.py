"""Layered artifact writer."""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from thesaurus.ids import file_sha256
from thesaurus.models import (
    AuditEvent,
    Concept,
    Document,
    FieldRecord,
    FileEntry,
    Form,
    LanguagesInfo,
    Link,
    Manifest,
    ModelsInfo,
    Relation,
    SourceInfo,
    View,
)
from thesaurus.types import Status


def write_artifact(
    *,
    path: Path,
    artifact_id: str,
    config: Any,
    source: SourceInfo,
    documents: Iterable[Document],
    fields: Iterable[FieldRecord],
    forms: Iterable[Form],
    concepts: Iterable[Concept],
    relations: Iterable[Relation],
    links: Iterable[Link],
    views: Iterable[View],
    audit: Iterable[AuditEvent],
    warnings: list[str],
) -> Manifest:
    """Write every collection and the manifest atomically."""
    target = Path(path)
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    tmp = parent / f".{target.name}.tmp-{uuid.uuid4().hex[:8]}"

    if target.exists() and not target.is_dir():
        raise FileExistsError(f"artifact path is not a directory: {target}")
    if target.exists() and any(target.iterdir()) and not config.output.overwrite:
        raise FileExistsError(f"artifact directory is not empty: {target}")

    tmp.mkdir(parents=True)
    try:
        counts: dict[str, int] = {}
        files: list[FileEntry] = []

        jsonl_collections = {
            "documents": ("documents.jsonl", list(documents)),
            "fields": ("fields.jsonl", list(fields)),
            "forms": ("forms.jsonl", list(forms)),
            "concepts": ("concepts.jsonl", list(concepts)),
            "relations": ("relations.jsonl", list(relations)),
            "links": ("links.jsonl", list(links)),
            "audit": ("audit.jsonl", list(audit)),
        }
        for name, (filename, items) in jsonl_collections.items():
            materialized = sorted(items, key=lambda item: item.id)
            _write_jsonl(tmp / filename, materialized)
            counts[name] = len(materialized)
            files.append(_entry(tmp / filename, name, len(materialized)))

        view_list = sorted(views, key=lambda item: item.id)
        _write_json(tmp / "views.json", [view.model_dump(mode="json") for view in view_list])
        counts["views"] = len(view_list)
        files.append(_entry(tmp / "views.json", "views", len(view_list)))

        produced = sorted(
            {
                form.language
                for form in jsonl_collections["forms"][1]
                if form.status in {Status.PROPOSED, Status.APPROVED}
            }
        )
        if not produced:
            produced = [config.languages.source]

        manifest = Manifest(
            artifact_id=artifact_id,
            source=source,
            languages=LanguagesInfo(
                source=config.languages.source,
                targets=config.languages.targets,
                produced=produced,
            ),
            models=ModelsInfo(
                llm=config.models.llm,
                embedding=config.models.embedding,
                base_url=config.models.base_url,
            ),
            config=_manifest_config(config),
            counts=counts,
            files=files,
            warnings=warnings,
        )
        _write_json(tmp / "manifest.json", manifest.model_dump(mode="json"))

        if target.exists():
            if any(target.iterdir()) and not config.output.overwrite:
                raise FileExistsError(f"artifact directory is not empty: {target}")
            shutil.rmtree(target)
        tmp.replace(target)
        return manifest
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _manifest_config(config: Any) -> dict[str, Any]:
    """Drop local paths that are meaningless and unsafe outside the build host."""
    data = config.model_dump(mode="json")
    data.get("input", {}).pop("path", None)
    data.get("output", {}).pop("path", None)
    data.get("translation", {}).pop("glossary", None)
    data.get("cache", {}).pop("path", None)
    return data


def _write_jsonl(path: Path, items: list[BaseModel]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for item in items:
            handle.write(item.model_dump_json())
            handle.write("\n")


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False),
        encoding="utf-8",
    )


def _entry(path: Path, collection: str, records: int) -> FileEntry:
    return FileEntry(
        path=path.name,
        collection=collection,
        sha256=file_sha256(path),
        records=records,
    )
