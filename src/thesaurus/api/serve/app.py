"""Read-only Artifact API."""

from __future__ import annotations

import io
import secrets
import zipfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.exceptions import HTTPException as StarletteHTTPException

from thesaurus.api.common import dump, envelope, error, group_records
from thesaurus.api.serve.store import ArtifactStore
from thesaurus.artifact.reader import Artifact, Collection
from thesaurus.models import AuditEvent, Concept, Document, FieldRecord, Form, Link, Relation, View

RESERVED = {"limit", "offset", "group_by", "sort", "order", "include"}
MODELS = {
    "documents": Document,
    "fields": FieldRecord,
    "forms": Form,
    "concepts": Concept,
    "relations": Relation,
    "links": Link,
    "views": View,
    "audit": AuditEvent,
}


def create_serve_app(
    root: str | Path | None = None,
    *,
    artifacts: list[str | Path] | None = None,
    token: str | None = None,
    title: str = "Thesaurus Artifact API",
) -> FastAPI:
    """Create the read-only serving app for one or more artifacts."""
    paths = [Path(item) for item in (artifacts or [])]
    if not paths and root is not None:
        paths = [Path(root)]
    if not paths:
        raise ValueError("provide an artifact root or an explicit artifact list")
    store = ArtifactStore(paths)

    app = FastAPI(title=title, version="1.0")
    app.state.store = store

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            return error(
                exc.status_code,
                str(detail.get("code", "error")),
                str(detail.get("message", detail)),
            )
        return error(exc.status_code, "error", str(detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        return error(422, "invalid_request", str(exc))

    dependency = _auth_dependency(token)
    router = APIRouter(dependencies=[Depends(dependency)] if dependency else [])

    @app.get("/health")
    def health() -> dict[str, Any]:
        return envelope({"status": "ok", "artifacts": len(store.list())})

    @app.get("/")
    def index() -> dict[str, Any]:
        return envelope(
            {
                "name": title,
                "artifacts": [artifact.artifact_id for artifact in store.list()],
                "docs": "/docs",
            }
        )

    @router.get("/artifacts")
    def list_artifacts() -> dict[str, Any]:
        return envelope([_summary(artifact) for artifact in store.list()])

    @router.get("/artifacts/{artifact_id}")
    def get_manifest(artifact_id: str) -> dict[str, Any]:
        artifact = _artifact(store, artifact_id)
        return envelope(dump(artifact.manifest))

    @router.get("/artifacts/{artifact_id}/export")
    def export_artifact(artifact_id: str) -> Response:
        artifact = _artifact(store, artifact_id)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(artifact.path.rglob("*")):
                if path.is_file() and not path.is_symlink():
                    archive.write(path, path.relative_to(artifact.path))
        return Response(
            content=buffer.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{artifact_id}.zip"'
            },
        )

    @router.get("/artifacts/{artifact_id}/{collection_name}")
    def list_collection(
        artifact_id: str,
        collection_name: str,
        request: Request,
        limit: Annotated[int, Query(ge=1, le=1000)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
        group_by: str | None = None,
        sort: str = "id",
        order: str = "asc",
    ) -> dict[str, Any]:
        artifact = _artifact(store, artifact_id)
        collection = _collection(artifact, collection_name)
        filters, unknown = _filters(collection, request)
        if unknown:
            return error(400, "invalid_filter", f"unknown filters: {sorted(unknown)}")

        if sort not in collection.model.model_fields:
            return error(400, "invalid_sort", f"unknown sort field: {sort}")
        if order not in {"asc", "desc"}:
            return error(400, "invalid_order", "order must be asc or desc")

        keys = [key for key in (group_by or "").split(",") if key]
        for key in keys:
            if key not in collection.model.model_fields:
                return error(400, "invalid_group", f"unknown group field: {key}")

        records = collection.filter(**filters)
        records.sort(key=lambda item: str(getattr(item, sort)), reverse=order == "desc")
        total = len(records)
        page = records[offset : offset + limit]
        data = group_records([dump(record) for record in page], keys)
        return envelope(
            data,
            {
                "count": total,
                "returned": len(page),
                "limit": limit,
                "offset": offset,
                "group_by": keys,
            },
        )

    @router.get("/artifacts/{artifact_id}/documents/{document_id:path}/bundle")
    def get_bundle(
        artifact_id: str, document_id: str, include: str | None = None
    ) -> dict[str, Any]:
        artifact = _artifact(store, artifact_id)
        selected = None
        if include is not None:
            selected = {part.strip() for part in include.split(",") if part.strip()}
            invalid = selected - {"fields", "forms", "concepts", "relations", "links"}
            if invalid:
                return error(400, "invalid_include", f"unknown includes: {sorted(invalid)}")
        bundle = artifact.bundle(document_id, include=selected)
        if bundle is None:
            return error(404, "document_not_found", f"document {document_id} not found")
        return envelope(dump(bundle))

    @router.get("/artifacts/{artifact_id}/{collection_name}/{record_id:path}")
    def get_record(
        artifact_id: str, collection_name: str, record_id: str
    ) -> dict[str, Any]:
        artifact = _artifact(store, artifact_id)
        collection = _collection(artifact, collection_name)
        record = collection.get(record_id)
        if record is None:
            return error(404, "record_not_found", f"{collection_name}/{record_id} not found")
        return envelope(dump(record))

    app.include_router(router)
    return app


def _artifact(store: ArtifactStore, artifact_id: str) -> Artifact:
    try:
        return store.get(artifact_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "artifact_not_found", "message": f"artifact {artifact_id} not mounted"},
        ) from exc


def _collection(artifact: Artifact, name: str) -> Collection:
    try:
        return artifact.collection(name)
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "collection_not_found", "message": f"unknown collection: {name}"},
        ) from exc


def _filters(collection: Collection, request: Request) -> tuple[dict[str, Any], set[str]]:
    filters: dict[str, Any] = {}
    unknown: set[str] = set()
    fields = collection.model.model_fields
    for key, raw in request.query_params.multi_items():
        if key in RESERVED:
            continue
        if key not in fields:
            unknown.add(key)
            continue
        try:
            filters[key] = _coerce(raw, fields[key].annotation)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_filter", "message": f"invalid value for {key}: {raw}"},
            ) from exc
    return filters, unknown


def _coerce(raw: str, annotation: Any) -> Any:
    origin = getattr(annotation, "__origin__", None)
    args = getattr(annotation, "__args__", ())
    if origin is not None or args:
        candidates = [arg for arg in args if arg is not type(None)]
        annotation = candidates[0] if candidates else str
        origin = getattr(annotation, "__origin__", None)
        args = getattr(annotation, "__args__", ())
    if annotation is bool:
        lowered = raw.casefold()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no"}:
            return False
        raise ValueError(raw)
    if annotation is int:
        return int(raw)
    if annotation is float:
        return float(raw)
    return raw


def _summary(artifact: Artifact) -> dict[str, Any]:
    manifest = artifact.manifest
    return {
        "artifact_id": manifest.artifact_id,
        "created_at": manifest.created_at.isoformat(),
        "languages": manifest.languages.model_dump(mode="json"),
        "counts": manifest.counts,
        "format_version": manifest.format_version,
    }


def _auth_dependency(token: str | None):
    if not token:
        return None

    async def check(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> None:
        supplied = x_api_key
        if authorization and authorization.lower().startswith("bearer "):
            supplied = authorization[7:]
        if not supplied or not secrets.compare_digest(supplied, token):
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "missing or invalid token"},
            )

    return check
