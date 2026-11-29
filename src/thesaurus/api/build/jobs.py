"""In-memory build jobs."""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from thesaurus.models import BuildProgress, BuildResult
from thesaurus.types import BuildStatus


@dataclass
class BuildJob:
    """One build request and its runtime state."""

    id: str
    temp_dir: Path
    status: BuildStatus = BuildStatus.QUEUED
    phase: str = "queued"
    progress: float = 0.0
    message: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    artifact_id: str | None = None
    artifact_path: str | None = None
    artifact_api_url: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None
    result: BuildResult | None = None

    @property
    def terminal(self) -> bool:
        return self.status in {
            BuildStatus.SUCCEEDED,
            BuildStatus.FAILED,
            BuildStatus.CANCELLED,
        }

    def update(self, event: BuildProgress) -> None:
        self.phase = event.phase
        self.progress = event.progress
        self.message = event.message
        if event.counts:
            self.counts = event.counts

    def snapshot(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "build_id": self.id,
            "status": self.status.value,
            "phase": self.phase,
            "progress": round(self.progress, 4),
            "message": self.message,
            "counts": self.counts,
            "warnings": self.warnings,
            "created_at": self.created_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "artifact_id": self.artifact_id,
            "artifact_path": self.artifact_path,
            "artifact_api_url": self.artifact_api_url,
            "error": self.error,
            "links": {
                "self": f"/builds/{self.id}",
                "events": f"/builds/{self.id}/events",
                "result": f"/builds/{self.id}/result",
            },
        }
        return data

    def set_status(self, status: BuildStatus) -> None:
        self.status = status
        now = datetime.now(UTC)
        if status == BuildStatus.RUNNING and self.started_at is None:
            self.started_at = now
        if status in {
            BuildStatus.SUCCEEDED,
            BuildStatus.FAILED,
            BuildStatus.CANCELLED,
        }:
            self.finished_at = now


class JobStore:
    """An in-memory job registry.

    Jobs do not survive a restart. Artifacts do, and the Artifact API mounts
    them by directory, so losing job metadata never loses a build.
    """

    def __init__(self) -> None:
        self._jobs: dict[str, BuildJob] = {}

    def create(self, temp_dir: Path) -> BuildJob:
        job = BuildJob(
            id=f"bld-{uuid.uuid4().hex[:16]}",
            temp_dir=temp_dir,
        )
        self._jobs[job.id] = job
        return job

    def get(self, build_id: str) -> BuildJob | None:
        return self._jobs.get(build_id)

    def list(self) -> list[BuildJob]:
        return sorted(self._jobs.values(), key=lambda job: job.created_at, reverse=True)

    def remove(self, build_id: str) -> BuildJob | None:
        return self._jobs.pop(build_id, None)
