from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest

from tests.search_fixture import build_search_artifact
from thesaurus import Artifact
from thesaurus.artifact import export_bundle, extract_bundle, validate_artifact
from thesaurus.cli import main


def test_export_extract_and_open_bundle(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    bundle = tmp_path / "portable.tar.gz"
    export_bundle(source, bundle)

    assert bundle.read_bytes()[:2] == b"\x1f\x8b"
    with tarfile.open(bundle, "r:gz") as archive:
        names = set(archive.getnames())
    assert "manifest.json" in names
    assert "documents.jsonl" in names
    assert not any(name.startswith("portable/") for name in names)

    restored = tmp_path / "restored"
    extract_bundle(bundle, restored)
    assert validate_artifact(restored).valid
    assert Artifact.open(restored).artifact_id == "search-demo"

    with Artifact.open(bundle) as artifact:
        assert artifact.origin == bundle
        assert artifact.artifact_id == "search-demo"
        assert len(artifact.forms.all()) > 0
        temporary = artifact.path
    assert not temporary.exists()


def test_artifact_can_export_itself(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    bundle = tmp_path / "first.tar.gz"

    with Artifact.open(source) as artifact:
        artifact.export_bundle(bundle)

    copy = tmp_path / "copy.tar.gz"
    target = tmp_path / "from-method"
    with Artifact.open(bundle) as artifact:
        artifact.export_bundle(copy)
        assert artifact.extract_bundle(copy, target) == target
    assert validate_artifact(target).valid


def test_extract_requires_a_safe_manifest_and_members(tmp_path: Path) -> None:
    missing = tmp_path / "missing.tar.gz"
    _write_tar(missing, {"readme.txt": b"no manifest"})
    with pytest.raises(ValueError, match="manifest"):
        extract_bundle(missing, tmp_path / "missing-out")

    unsafe = tmp_path / "unsafe.tar.gz"
    _write_tar(unsafe, {"manifest.json": b"{}", "../escape.txt": b"bad"})
    target = tmp_path / "unsafe-out"
    with pytest.raises(ValueError, match="unsafe"):
        extract_bundle(unsafe, target)
    assert not (tmp_path / "escape.txt").exists()
    assert not target.exists()


def test_hash_mismatch_bundle_is_rejected(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    bundle = tmp_path / "valid.tar.gz"
    export_bundle(source, bundle)

    files = _read_tar(bundle)
    files["documents.jsonl"] += b"\n"
    corrupt = tmp_path / "corrupt.tar.gz"
    _write_tar(corrupt, files)

    target = tmp_path / "corrupt-out"
    with pytest.raises(ValueError, match="artifact is invalid"):
        extract_bundle(corrupt, target)
    assert not target.exists()

    with pytest.raises(ValueError, match="artifact is invalid"):
        Artifact.open(corrupt)


def test_extract_respects_overwrite(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    bundle = tmp_path / "portable.tar.gz"
    export_bundle(source, bundle)
    target = tmp_path / "restored"
    target.mkdir()
    (target / "keep.txt").write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError):
        extract_bundle(bundle, target)
    assert (target / "keep.txt").exists()

    extract_bundle(bundle, target, overwrite=True)
    assert (target / "manifest.json").is_file()
    assert not (target / "keep.txt").exists()


def test_export_validates_source(tmp_path: Path) -> None:
    source = build_search_artifact(tmp_path)
    with (source / "documents.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("\n")

    with pytest.raises(ValueError, match="artifact is invalid"):
        export_bundle(source, tmp_path / "broken.tar.gz")


def test_bundle_cli(tmp_path: Path, capsys) -> None:
    source = build_search_artifact(tmp_path)
    bundle = tmp_path / "cli.tar.gz"
    target = tmp_path / "cli-artifact"

    assert main(["export", "--artifact", str(source), "--output", str(bundle)]) == 0
    assert bundle.is_file()
    assert main(["extract", "--bundle", str(bundle), "--output", str(target)]) == 0
    assert (target / "manifest.json").is_file()
    assert main(["validate", "--artifact", str(target)]) == 0
    assert "valid" in capsys.readouterr().out


def _write_tar(path: Path, files: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))


def _read_tar(path: Path) -> dict[str, bytes]:
    with tarfile.open(path, "r:gz") as archive:
        return {
            name: archive.extractfile(name).read()
            for name in archive.getnames()
        }
