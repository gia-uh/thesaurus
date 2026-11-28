"""Mounting and reloading artifact directories."""

from __future__ import annotations

import threading
from pathlib import Path

from thesaurus.artifact.reader import Artifact


class ArtifactStore:
    """A set of artifacts mounted by id.

    Mounting is read-only: the store opens manifests and never writes to the
    artifact directories. A mount path can be an artifact directory or a root
    that contains several artifact directories. ``reload`` re-scans mounts so
    newly published artifacts become visible without a restart.
    """

    def __init__(self, paths: list[Path] | None = None) -> None:
        self._roots: list[Path] = [Path(path) for path in (paths or [])]
        self._artifacts: dict[str, Artifact] = {}
        self._lock = threading.RLock()
        self._reload()

    @classmethod
    def scan(cls, root: str | Path) -> ArtifactStore:
        """Mount every artifact directory under a root."""
        return cls([Path(root)])

    @property
    def paths(self) -> list[Path]:
        return list(self._roots)

    def reload(self) -> None:
        """Re-scan mounts and reopen every artifact."""
        with self._lock:
            self._reload()

    def add(self, path: str | Path) -> Artifact:
        """Mount one artifact directory or root."""
        root = Path(path)
        artifact = Artifact.open(root)
        with self._lock:
            existing = self._artifacts.get(artifact.artifact_id)
            if existing is not None and existing.path.resolve() != artifact.path.resolve():
                raise ValueError(
                    f"artifact id {artifact.artifact_id!r} is already mounted from "
                    f"{existing.path}"
                )
            self._artifacts[artifact.artifact_id] = artifact
            if root not in self._roots:
                self._roots.append(root)
        return artifact

    def get(self, artifact_id: str) -> Artifact:
        """Return a mounted artifact or raise ``KeyError``."""
        with self._lock:
            try:
                return self._artifacts[artifact_id]
            except KeyError as exc:
                raise KeyError(f"artifact not mounted: {artifact_id}") from exc

    def list(self) -> list[Artifact]:
        """Return every mounted artifact."""
        with self._lock:
            return sorted(self._artifacts.values(), key=lambda item: item.artifact_id)

    def _reload(self) -> None:
        artifacts: dict[str, Artifact] = {}
        for root in self._roots:
            for directory in discover_artifacts(root):
                artifact = Artifact.open(directory)
                existing = artifacts.get(artifact.artifact_id)
                if existing is not None and existing.path.resolve() != artifact.path.resolve():
                    raise ValueError(
                        f"duplicate artifact id {artifact.artifact_id!r}: "
                        f"{existing.path} and {artifact.path}"
                    )
                artifacts[artifact.artifact_id] = artifact
        self._artifacts = artifacts


def discover_artifacts(root: str | Path) -> list[Path]:
    """Return artifact directories under a root, or the root itself."""
    path = Path(root)
    if (path / "manifest.json").is_file():
        return [path]
    if not path.is_dir():
        return []
    return sorted(
        child
        for child in path.iterdir()
        if child.is_dir() and (child / "manifest.json").is_file()
    )
