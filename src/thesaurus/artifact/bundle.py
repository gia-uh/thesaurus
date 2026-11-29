"""Portable tar.gz bundles for compiled artifacts."""

from __future__ import annotations

import gzip
import io
import os
import shutil
import tarfile
import tempfile
import uuid
from pathlib import Path, PurePosixPath

from thesaurus.artifact.validate import validate_artifact


def bundle_bytes(source: str | Path, *, validate: bool = True) -> bytes:
    """Build an artifact tar.gz in memory.

    The bundle contains the artifact files at its root, so extracting it yields
    a directory that ``Artifact.open`` and the Artifact API can mount directly.
    """
    root = _source_root(source)
    if validate:
        _validate(root)
    buffer = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as compressed,
        tarfile.open(
            fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT
        ) as archive,
    ):
        _add_files(archive, root)
    return buffer.getvalue()


def export_bundle(
    source: str | Path,
    target: str | Path,
    *,
    overwrite: bool = False,
    validate: bool = True,
) -> Path:
    """Write one artifact to a portable tar.gz bundle."""
    root = _source_root(source)
    if validate:
        _validate(root)
    destination = Path(target)
    if destination.is_dir():
        raise IsADirectoryError(f"bundle target is a directory: {destination}")
    if destination.exists() and not overwrite:
        raise FileExistsError(f"bundle already exists: {destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(
        f".{destination.name}.tmp-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    )
    try:
        with (
            temporary.open("wb") as raw,
            gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed,
            tarfile.open(
                fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT
            ) as archive,
        ):
            _add_files(archive, root)
        os.replace(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def extract_bundle(
    bundle: str | Path,
    target: str | Path,
    *,
    overwrite: bool = False,
    validate: bool = True,
) -> Path:
    """Extract a tar.gz bundle into a chosen directory."""
    source = Path(bundle)
    if not source.is_file():
        raise ValueError(f"not an artifact bundle: {source}")
    destination = Path(target)
    if destination.exists() and not destination.is_dir():
        raise FileExistsError(f"target is not a directory: {destination}")
    if destination.exists() and any(destination.iterdir()) and not overwrite:
        raise FileExistsError(f"target directory is not empty: {destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{destination.name}.tmp-", dir=destination.parent)
    )
    try:
        _extract_tar(source, temporary)
        if validate:
            _validate(temporary)
        if destination.exists():
            shutil.rmtree(destination)
        temporary.replace(destination)
        return destination
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def _source_root(source: str | Path) -> Path:
    root = Path(source)
    if not (root / "manifest.json").is_file():
        raise FileNotFoundError(f"not an artifact directory: {root}")
    return root


def _validate(root: Path) -> None:
    report = validate_artifact(root)
    if not report.valid:
        errors = "; ".join(f"{issue.code}: {issue.message}" for issue in report.errors)
        raise ValueError(f"artifact is invalid: {errors}")


def _add_files(archive: tarfile.TarFile, root: Path) -> None:
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        name = path.relative_to(root).as_posix()
        if len(name.encode("utf-8")) > 100:
            raise ValueError(f"bundle member name is too long for USTAR: {name}")
        info = archive.gettarinfo(str(path), arcname=name)
        info.mtime = 0
        info.uid = 0
        info.gid = 0
        info.uname = ""
        info.gname = ""
        info.mode = 0o644
        with path.open("rb") as handle:
            archive.addfile(info, handle)


def _extract_tar(bundle: Path, target: Path) -> None:
    try:
        with tarfile.open(bundle, "r:gz") as archive:
            members = _members(archive)
            if "manifest.json" not in {member.name for member in members}:
                raise ValueError("bundle does not contain manifest.json")
            for member in members:
                relative = PurePosixPath(member.name)
                output = target.joinpath(*relative.parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise ValueError(f"cannot read bundle member: {member.name}")
                with extracted, output.open("wb") as handle:
                    shutil.copyfileobj(extracted, handle)
    except (tarfile.TarError, OSError) as exc:
        raise ValueError(f"invalid artifact bundle: {exc}") from exc


def _members(archive: tarfile.TarFile) -> list[tarfile.TarInfo]:
    members: list[tarfile.TarInfo] = []
    seen: set[str] = set()
    for member in archive.getmembers():
        if member.isdir():
            continue
        if not member.isreg():
            raise ValueError(f"only regular files are allowed in bundles: {member.name}")
        name = member.name
        relative = PurePosixPath(name)
        if (
            name.startswith("/")
            or "\\" in name
            or relative.is_absolute()
            or ".." in relative.parts
        ):
            raise ValueError(f"unsafe bundle member: {name}")
        if name in seen:
            raise ValueError(f"duplicate bundle member: {name}")
        seen.add(name)
        members.append(member)
    return members
