"""Build API: accepts builds, runs the compiler, and manages Artifact APIs."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import tempfile
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from thesaurus.api.build.jobs import BuildJob, JobStore
from thesaurus.api.build.servers import ServerManager
from thesaurus.api.common import dump, envelope, error
from thesaurus.artifact import validate_artifact
from thesaurus.compiler.core import Compiler
from thesaurus.config import CompilerConfig, load_config
from thesaurus.types import BuildStatus

logger = logging.getLogger(__name__)
_SLUG = re.compile(r"[^a-z0-9]+")
_ARTIFACT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass
class BuildSettings:
    """Runtime settings for the Build API."""

    output_root: Path
    token: str | None = None
    temp_root: Path | None = None
    max_concurrent_builds: int = 1
    artifact_api_host: str = "127.0.0.1"
    artifact_api_token: str | None = None
    artifact_api_port: int = 0

    def __post_init__(self) -> None:
        self.output_root = Path(self.output_root).resolve()
        self.output_root.mkdir(parents=True, exist_ok=True)
        if self.temp_root is None:
            self.temp_root = self.output_root / ".builds"
        self.temp_root = Path(self.temp_root).resolve()
        self.temp_root.mkdir(parents=True, exist_ok=True)
        self.max_concurrent_builds = max(1, self.max_concurrent_builds)

    def within_output(self, path: str | Path) -> Path:
        resolved = Path(path).resolve()
        if resolved != self.output_root and self.output_root not in resolved.parents:
            raise ValueError(f"path is outside the artifact root: {path}")
        return resolved


class ServerRequest(BaseModel):
    """Request to start an Artifact API instance."""

    root: str
    port: int = Field(default=0, ge=0, le=65535)


def create_build_app(settings: BuildSettings) -> FastAPI:
    """Create the artifact-generation service."""
    if not settings.token:
        raise ValueError(
            "the Build API requires an auth token; set BuildSettings.token "
            "or the configured token environment variable"
        )
    jobs = JobStore()
    manager = ServerManager(host=settings.artifact_api_host, token=settings.artifact_api_token)
    semaphore = asyncio.Semaphore(settings.max_concurrent_builds)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        pending = []
        for job in jobs.list():
            if job.task is not None and not job.task.done():
                job.cancel_event.set()
                job.task.cancel()
                pending.append(job.task)
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await manager.stop_all()

    app = FastAPI(title="Thesaurus Build API", version="1.0", lifespan=lifespan)
    app.state.jobs = jobs
    app.state.servers = manager
    app.state.settings = settings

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

    dependency = _auth_dependency(settings.token)
    router = APIRouter(dependencies=[Depends(dependency)] if dependency else [])

    @app.get("/health")
    def health() -> dict[str, Any]:
        return envelope({"status": "ok", "builds": len(jobs.list())})

    @app.get("/")
    def index() -> dict[str, Any]:
        return envelope({"name": "Thesaurus Build API", "docs": "/docs"})

    @router.post("/builds", status_code=202)
    async def create_build(
        config: Annotated[UploadFile, File()],
        corpus: Annotated[UploadFile, File()],
        artifact_id: Annotated[str | None, Form()] = None,
        serve: Annotated[bool, Form()] = False,
        overwrite: Annotated[bool, Form()] = False,
    ) -> dict[str, Any]:
        temp_dir = Path(tempfile.mkdtemp(prefix="build-", dir=settings.temp_root))
        try:
            config_path = temp_dir / "config.yaml"
            config_path.write_bytes(await config.read())
            corpus_name = Path(corpus.filename or "corpus.jsonl").name
            corpus_path = temp_dir / corpus_name
            corpus_path.write_bytes(await corpus.read())
            compiler_config = load_config(config_path)
        except Exception as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            return error(400, "invalid_config", str(exc))

        resolved_id = _resolve_artifact_id(
            artifact_id or compiler_config.output.artifact_id or corpus_path.stem
        )
        if resolved_id is None:
            shutil.rmtree(temp_dir, ignore_errors=True)
            return error(400, "invalid_artifact_id", "artifact id is not a safe path segment")

        output = settings.output_root / resolved_id
        if output.exists() and not output.is_dir():
            shutil.rmtree(temp_dir, ignore_errors=True)
            return error(
                409,
                "artifact_exists",
                f"artifact path is not a directory: {output}",
            )
        if output.exists() and any(output.iterdir()) and not overwrite:
            shutil.rmtree(temp_dir, ignore_errors=True)
            return error(
                409,
                "artifact_exists",
                f"artifact directory already exists: {output}",
            )

        compiler_config.input.path = corpus_path
        compiler_config.output.path = output
        compiler_config.output.artifact_id = resolved_id
        compiler_config.output.overwrite = overwrite
        if (
            compiler_config.cache.path is not None
            and temp_dir in compiler_config.cache.path.parents
        ):
            compiler_config.cache.path = settings.output_root / ".thesaurus-cache"

        job = jobs.create(temp_dir)
        job.artifact_id = resolved_id
        job.artifact_path = str(output)
        job.task = asyncio.create_task(
            _run_build(job, compiler_config, serve, settings, manager, semaphore),
            name=f"build-{job.id}",
        )
        return envelope(job.snapshot())

    @router.get("/builds")
    def list_builds() -> dict[str, Any]:
        return envelope([job.snapshot() for job in jobs.list()])

    @router.get("/builds/{build_id}")
    def get_build(build_id: str) -> dict[str, Any]:
        return envelope(_job(jobs, build_id).snapshot())

    @router.get("/builds/{build_id}/result")
    def get_result(build_id: str) -> dict[str, Any]:
        job = _job(jobs, build_id)
        if job.status != BuildStatus.SUCCEEDED or job.result is None:
            return error(
                409,
                "build_not_finished",
                f"build {build_id} is {job.status.value}",
            )
        result = job.result
        return envelope(
            {
                **job.snapshot(),
                "artifact_path": str(result.path),
                "manifest": dump(result.manifest),
                "counts": result.counts,
                "cache": dump(result.cache),
                "duration_ms": result.duration_ms,
            }
        )

    @router.post("/builds/{build_id}/cancel", status_code=202)
    async def cancel_build(build_id: str) -> dict[str, Any]:
        job = _job(jobs, build_id)
        if job.terminal:
            return error(409, "build_finished", f"build {build_id} is {job.status.value}")
        job.cancel_event.set()
        if job.task is not None and not job.task.done():
            job.task.cancel()
        if job.status == BuildStatus.QUEUED:
            job.set_status(BuildStatus.CANCELLED)
        return envelope(job.snapshot())

    @router.delete("/builds/{build_id}")
    async def delete_build(build_id: str) -> dict[str, Any]:
        job = _job(jobs, build_id)
        if job.task is not None and not job.task.done():
            job.cancel_event.set()
            job.task.cancel()
            with suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(job.task, timeout=5)
        shutil.rmtree(job.temp_dir, ignore_errors=True)
        jobs.remove(build_id)
        return envelope({"deleted": build_id})

    @router.get("/builds/{build_id}/events")
    async def build_events(build_id: str, request: Request) -> StreamingResponse:
        _job(jobs, build_id)

        async def stream():
            previous = ""
            while True:
                job = jobs.get(build_id)
                if job is None:
                    return
                snapshot = json.dumps(job.snapshot(), ensure_ascii=False)
                if snapshot != previous:
                    yield f"event: progress\ndata: {snapshot}\n\n"
                    previous = snapshot
                if job.terminal:
                    yield f"event: done\ndata: {snapshot}\n\n"
                    return
                if await request.is_disconnected():
                    return
                await asyncio.sleep(0.25)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @router.get("/servers")
    def list_servers() -> dict[str, Any]:
        return envelope([dump(info) for info in manager.list()])

    @router.post("/servers", status_code=201)
    async def start_server(request: ServerRequest) -> dict[str, Any]:
        try:
            root = settings.within_output(request.root)
        except ValueError as exc:
            return error(400, "invalid_root", str(exc))
        try:
            info = await manager.start(root, port=request.port)
        except Exception as exc:
            return error(500, "server_start_failed", str(exc))
        return envelope(dump(info))

    @router.delete("/servers/{server_id}")
    async def stop_server(server_id: str) -> dict[str, Any]:
        if not await manager.stop(server_id):
            return error(404, "server_not_found", f"server {server_id} not found")
        return envelope({"stopped": server_id})

    app.include_router(router)
    return app


async def _run_build(
    job: BuildJob,
    config: CompilerConfig,
    serve: bool,
    settings: BuildSettings,
    manager: ServerManager,
    semaphore: asyncio.Semaphore,
) -> None:
    async with semaphore:
        job.set_status(BuildStatus.RUNNING)
        job.message = "starting"
        try:
            result = await Compiler(config).build(
                progress=job.update, cancel_event=job.cancel_event
            )
        except asyncio.CancelledError:
            job.set_status(BuildStatus.CANCELLED)
            job.message = "cancelled"
            return
        except Exception as exc:  # noqa: BLE001 - surfaced through the job
            logger.exception("build %s failed", job.id)
            job.error = str(exc)
            job.set_status(BuildStatus.FAILED)
            job.message = "failed"
            return

        try:
            validation = validate_artifact(result.path)
        except Exception as exc:  # noqa: BLE001 - surfaced through the job
            logger.exception("artifact validation raised for %s", job.id)
            job.error = f"artifact validation failed: {exc}"
            job.set_status(BuildStatus.FAILED)
            job.message = "validation failed"
            return
        if not validation.valid:
            details = "; ".join(
                f"{issue.code}: {issue.message}" for issue in validation.errors
            )
            job.error = f"artifact validation failed: {details}"
            job.counts = result.counts
            job.set_status(BuildStatus.FAILED)
            job.message = "validation failed"
            return

        job.result = result
        job.counts = result.counts
        job.warnings = result.warnings
        job.artifact_id = result.artifact_id
        job.artifact_path = str(result.path)
        if serve:
            try:
                info = await manager.ensure(
                    settings.output_root, port=settings.artifact_api_port
                )
                job.artifact_api_url = info.url
            except Exception as exc:  # noqa: BLE001 - the build itself succeeded
                logger.exception("artifact API failed to start for %s", job.id)
                job.warnings = [
                    *job.warnings,
                    f"artifact API failed to start: {exc}",
                ]
        job.set_status(BuildStatus.SUCCEEDED)
        job.message = "artifact written"


def _job(jobs: JobStore, build_id: str) -> BuildJob:
    job = jobs.get(build_id)
    if job is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "build_not_found", "message": f"build {build_id} not found"},
        )
    return job


def _resolve_artifact_id(value: str) -> str | None:
    slug = _SLUG.sub("-", value.casefold()).strip("-")
    if not slug or not _ARTIFACT_ID.match(slug) or slug in {".", ".."}:
        return None
    return slug


def _auth_dependency(token: str | None):
    if not token:
        return None

    async def check(
        authorization: Annotated[str | None, Header()] = None,
        x_api_key: Annotated[str | None, Header()] = None,
    ) -> None:
        import secrets

        supplied = x_api_key
        if authorization and authorization.lower().startswith("bearer "):
            supplied = authorization[7:]
        if not supplied or not secrets.compare_digest(supplied, token):
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthorized", "message": "missing or invalid token"},
            )

    return check
