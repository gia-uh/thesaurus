from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.fakes import compile_fixture
from thesaurus.api.serve.app import create_serve_app
from thesaurus.models import Record


def sample_records() -> list[Record]:
    return [
        Record(
            id="doc-1",
            language="es",
            fields={"title": "Pabellón de robótica", "body": "Robots y drones"},
        ),
        Record(
            id="doc-2",
            language="es",
            fields={"title": "Pabellón de energía", "body": "Paneles solares"},
        ),
    ]


@pytest.fixture
async def artifact_path(tmp_path: Path) -> Path:
    result, _, _, _ = await compile_fixture(tmp_path, sample_records())
    return result.path


def test_lists_manifest_and_collections(artifact_path: Path) -> None:
    client = TestClient(create_serve_app(root=artifact_path.parent))

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["data"]["artifacts"] == 1

    mounted = client.get("/artifacts").json()
    assert [item["artifact_id"] for item in mounted["data"]] == ["artifact"]

    manifest = client.get("/artifacts/artifact").json()
    assert manifest["data"]["counts"]["documents"] == 2

    documents = client.get("/artifacts/artifact/documents").json()
    assert documents["meta"]["count"] == 2
    assert len(documents["data"]) == 2

    document = client.get("/artifacts/artifact/documents/doc-1").json()
    assert document["data"]["fields"]["title"] == "Pabellón de robótica"

    fields = client.get("/artifacts/artifact/fields?document_id=doc-1").json()
    assert fields["meta"]["count"] == 2

    terms = client.get("/artifacts/artifact/forms?language=en&type=term").json()
    assert terms["data"]
    assert all(item["language"] == "en" for item in terms["data"])
    assert all(item["type"] == "term" for item in terms["data"])


def test_grouping_pagination_and_errors(artifact_path: Path) -> None:
    client = TestClient(create_serve_app(root=artifact_path.parent))

    grouped = client.get(
        "/artifacts/artifact/forms?group_by=language,type&limit=2"
    ).json()
    assert grouped["meta"]["group_by"] == ["language", "type"]
    assert set(grouped["data"]) == {"es", "en"}
    assert sum(len(items) for types in grouped["data"].values() for items in types.values()) == 2

    paged = client.get("/artifacts/artifact/forms?limit=3&offset=1&sort=language&order=desc")
    assert paged.status_code == 200
    assert len(paged.json()["data"]) == 3
    assert paged.json()["meta"]["count"] > 3

    unknown_filter = client.get("/artifacts/artifact/forms?nope=1")
    assert unknown_filter.status_code == 400
    assert unknown_filter.json()["error"]["code"] == "invalid_filter"

    unknown_group = client.get("/artifacts/artifact/forms?group_by=nope")
    assert unknown_group.status_code == 400

    assert client.get("/artifacts/unknown").status_code == 404
    assert client.get("/artifacts/artifact/nope").status_code == 404
    assert client.get("/artifacts/artifact/documents/missing").status_code == 404


def test_bundle_and_export(artifact_path: Path) -> None:
    client = TestClient(create_serve_app(root=artifact_path.parent))

    bundle = client.get("/artifacts/artifact/documents/doc-1/bundle").json()
    assert bundle["data"]["document"]["id"] == "doc-1"
    assert bundle["data"]["fields"]
    assert bundle["data"]["forms"]
    assert bundle["data"]["concepts"]

    partial = client.get(
        "/artifacts/artifact/documents/doc-1/bundle?include=fields"
    ).json()
    assert partial["data"]["forms"] == []

    bad_include = client.get(
        "/artifacts/artifact/documents/doc-1/bundle?include=nope"
    )
    assert bad_include.status_code == 400

    response = client.get("/artifacts/artifact/export")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/gzip"
    with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
        names = set(archive.getnames())
    assert {"manifest.json", "documents.jsonl", "forms.jsonl"} <= names


def test_auth(artifact_path: Path) -> None:
    client = TestClient(create_serve_app(root=artifact_path.parent, token="s3cret"))

    assert client.get("/health").status_code == 200
    assert client.get("/artifacts").status_code == 401
    assert client.get("/artifacts", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/artifacts", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert (
        client.get("/artifacts", headers={"Authorization": "Bearer s3cret"}).status_code
        == 200
    )


async def test_document_ids_with_slashes(tmp_path: Path) -> None:
    result, _, _, _ = await compile_fixture(
        tmp_path,
        [Record(id="folder/doc-1", language="es", fields={"title": "Hola"})],
    )
    client = TestClient(create_serve_app(root=result.path.parent))

    document = client.get("/artifacts/artifact/documents/folder/doc-1")
    assert document.status_code == 200
    assert document.json()["data"]["id"] == "folder/doc-1"

    bundle = client.get("/artifacts/artifact/documents/folder/doc-1/bundle")
    assert bundle.status_code == 200
    assert bundle.json()["data"]["document"]["id"] == "folder/doc-1"


async def test_multiple_artifacts_and_reload(tmp_path: Path) -> None:
    from tests.fakes import FakeEmbedder, FakeGenerator, FakeTranslator, build_config
    from thesaurus.api.serve.store import ArtifactStore
    from thesaurus.artifact import Artifact
    from thesaurus.compiler import Compiler

    for directory, artifact_id in ((tmp_path / "one", "alpha"), (tmp_path / "two", "beta")):
        config = build_config(
            directory,
            output={"path": str(directory / artifact_id), "artifact_id": artifact_id},
        )
        await Compiler(
            config,
            generator=FakeGenerator(),
            translator=FakeTranslator(),
            embedder=FakeEmbedder(),
        ).build(sample_records())

    client = TestClient(
        create_serve_app(
            artifacts=[tmp_path / "one" / "alpha", tmp_path / "two" / "beta"]
        )
    )
    mounted = {item["artifact_id"] for item in client.get("/artifacts").json()["data"]}
    assert mounted == {"alpha", "beta"}
    assert client.get("/artifacts/alpha/documents").status_code == 200
    assert client.get("/artifacts/beta/documents").status_code == 200

    store = ArtifactStore([tmp_path / "one"])
    assert {artifact.artifact_id for artifact in store.list()} == {"alpha"}
    config = build_config(
        tmp_path / "one",
        output={"path": str(tmp_path / "one" / "gamma"), "artifact_id": "gamma"},
    )
    await Compiler(
        config,
        generator=FakeGenerator(),
        translator=FakeTranslator(),
        embedder=FakeEmbedder(),
    ).build(sample_records())
    store.reload()
    assert {artifact.artifact_id for artifact in store.list()} == {"alpha", "gamma"}
    assert Artifact.open(tmp_path / "one" / "gamma").artifact_id == "gamma"
