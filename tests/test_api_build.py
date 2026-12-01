from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import thesaurus.api.build.app as build_api
from tests.fakes import FakeEmbedder, FakeGenerator, FakeTranslator
from thesaurus.api.build.app import BuildSettings, create_build_app
from thesaurus.artifact import Artifact, ValidationIssue, ValidationReport
from thesaurus.compiler import Compiler as RealCompiler
from thesaurus.models import BuildProgress

CONFIG = """
input:
  path: corpus.jsonl
  format: jsonl
languages:
  source: es
  targets: [en]
models:
  llm: fake-llm
  embedding: fake-embedding
output:
  path: artifact
"""

CORPUS = (
    '{"id": "doc-1", "language": "es", "title": "Pabellón de robótica"}\n'
    '{"id": "doc-2", "language": "es", "title": "Pabellón de energía"}\n'
)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def factory(config):
        return RealCompiler(
            config,
            generator=FakeGenerator(),
            translator=FakeTranslator(),
            embedder=FakeEmbedder(),
        )

    monkeypatch.setattr(build_api, "Compiler", factory)
    settings = BuildSettings(output_root=tmp_path / "artifacts", token="build-token")
    with TestClient(create_build_app(settings)) as test_client:
        yield test_client


def auth() -> dict[str, str]:
    return {"Authorization": "Bearer build-token"}


def start_build(client: TestClient, **data: str):
    return client.post(
        "/builds",
        files={
            "config": ("config.yaml", CONFIG, "text/yaml"),
            "corpus": ("corpus.jsonl", CORPUS, "application/x-ndjson"),
        },
        data=data,
        headers=auth(),
    )


def wait_for(client: TestClient, build_id: str, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        payload = client.get(f"/builds/{build_id}", headers=auth()).json()["data"]
        if payload["status"] in {"succeeded", "failed", "cancelled"}:
            return payload
        time.sleep(0.05)
    raise AssertionError(f"build {build_id} did not finish")


def test_build_job_lifecycle(client: TestClient, tmp_path: Path) -> None:
    response = start_build(client, artifact_id="demo", serve="false")
    assert response.status_code == 202
    build_id = response.json()["data"]["build_id"]

    job = wait_for(client, build_id)
    assert job["status"] == "succeeded", job["error"]
    assert job["artifact_id"] == "demo"
    assert job["counts"]["documents"] == 2

    result = client.get(f"/builds/{build_id}/result", headers=auth()).json()["data"]
    assert result["manifest"]["artifact_id"] == "demo"
    assert result["counts"]["forms"] > 0
    assert (tmp_path / "artifacts" / "demo" / "manifest.json").is_file()
    assert Artifact.open(tmp_path / "artifacts" / "demo").manifest.counts["documents"] == 2

    assert client.get("/builds", headers=auth()).json()["data"]
    assert client.delete(f"/builds/{build_id}", headers=auth()).status_code == 200
    assert client.get(f"/builds/{build_id}", headers=auth()).status_code == 404


def test_build_api_requires_a_token(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="requires an auth token"):
        create_build_app(BuildSettings(output_root=tmp_path / "artifacts"))


def test_build_requires_auth(client: TestClient) -> None:
    assert client.get("/builds").status_code == 401
    assert client.get("/builds", headers=auth()).status_code == 200
    assert client.get("/health").status_code == 200


def test_invalid_config_and_existing_artifact(client: TestClient) -> None:
    response = client.post(
        "/builds",
        files={
            "config": ("config.yaml", "input: {}\n", "text/yaml"),
            "corpus": ("corpus.jsonl", CORPUS, "application/x-ndjson"),
        },
        headers=auth(),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_config"

    created = start_build(client, artifact_id="demo")
    assert created.status_code == 202
    first = wait_for(client, created.json()["data"]["build_id"])
    assert first["status"] == "succeeded"
    conflict = start_build(client, artifact_id="demo", overwrite="false")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "artifact_exists"

    overwrite = start_build(client, artifact_id="demo", overwrite="true")
    assert overwrite.status_code == 202
    assert wait_for(client, overwrite.json()["data"]["build_id"])["status"] == "succeeded"


def test_build_events_stream(client: TestClient) -> None:
    response = start_build(client, artifact_id="events", serve="false")
    build_id = response.json()["data"]["build_id"]
    wait_for(client, build_id)

    with client.stream(
        "GET", f"/builds/{build_id}/events", headers=auth()
    ) as stream:
        assert stream.status_code == 200
        assert stream.headers["content-type"].startswith("text/event-stream")
        lines = [line for line in stream.iter_lines() if line]
    assert "event: done" in lines
    assert any(line.startswith("data: ") for line in lines)


def test_build_api_fails_invalid_artifact(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def invalid(_path):
        return ValidationReport(
            path="artifact",
            artifact_id="artifact",
            valid=False,
            issues=[
                ValidationIssue(
                    level="error",
                    code="test_invalid",
                    message="deliberately invalid",
                )
            ],
        )

    monkeypatch.setattr(build_api, "validate_artifact", invalid)
    response = start_build(client, artifact_id="invalid")
    job = wait_for(client, response.json()["data"]["build_id"])
    assert job["status"] == "failed"
    assert "artifact validation failed" in job["error"]
    result = client.get(
        f"/builds/{job['build_id']}/result", headers=auth()
    )
    assert result.status_code == 409


def test_build_api_passes_generation_toggles(client: TestClient) -> None:
    config = CONFIG + """
forms:
  paraphrases: 0
  queries: 0
  terms: 0
  answer: 0
generation:
  concepts: false
  relations: false
"""
    response = client.post(
        "/builds",
        files={
            "config": ("config.yaml", config, "text/yaml"),
            "corpus": ("corpus.jsonl", CORPUS, "application/x-ndjson"),
        },
        data={"artifact_id": "empty-layers"},
        headers=auth(),
    )
    assert response.status_code == 202
    job = wait_for(client, response.json()["data"]["build_id"])
    assert job["status"] == "succeeded", job["error"]
    result = client.get(
        f"/builds/{job['build_id']}/result", headers=auth()
    ).json()["data"]
    assert result["counts"]["forms"] == 0
    assert result["counts"]["concepts"] == 0
    assert result["counts"]["relations"] == 0
    assert result["counts"]["links"] == 0
    assert result["counts"]["documents"] == 2


def test_build_api_reuses_incremental_cache(client: TestClient) -> None:
    first = start_build(client, artifact_id="cached")
    first_job = wait_for(client, first.json()["data"]["build_id"])
    assert first_job["status"] == "succeeded"
    first_result = client.get(
        f"/builds/{first_job['build_id']}/result", headers=auth()
    ).json()["data"]
    assert first_result["cache"]["misses"] > 0

    second = start_build(client, artifact_id="cached", overwrite="true")
    second_job = wait_for(client, second.json()["data"]["build_id"])
    assert second_job["status"] == "succeeded"
    second_result = client.get(
        f"/builds/{second_job['build_id']}/result", headers=auth()
    ).json()["data"]
    assert second_result["cache"]["hits"] > 0
    assert second_result["cache"]["misses"] == 0


def test_build_api_does_not_serve_artifacts(client: TestClient) -> None:
    assert client.get("/artifacts").status_code == 404


def test_cancel_running_build(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    class SlowCompiler:
        def __init__(self, config):
            self.config = config

        async def build(self, progress=None, cancel_event=None):
            for step in range(100):
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError
                if progress:
                    progress(
                        BuildProgress(
                            phase="generate",
                            progress=step / 100,
                            message="working",
                        )
                    )
                await asyncio.sleep(0.02)
            raise AssertionError("build should have been cancelled")

    monkeypatch.setattr(build_api, "Compiler", SlowCompiler)
    response = start_build(client, artifact_id="slow", serve="false")
    build_id = response.json()["data"]["build_id"]
    time.sleep(0.1)
    cancel = client.post(f"/builds/{build_id}/cancel", headers=auth())
    assert cancel.status_code == 202
    job = wait_for(client, build_id)
    assert job["status"] == "cancelled"


def test_build_can_launch_artifact_api(
    client: TestClient, tmp_path: Path
) -> None:
    response = start_build(client, artifact_id="served", serve="true")
    build_id = response.json()["data"]["build_id"]
    job = wait_for(client, build_id)
    assert job["status"] == "succeeded", job["error"]
    assert job["artifact_api_url"]

    servers = client.get("/servers", headers=auth()).json()["data"]
    assert len(servers) == 1
    assert servers[0]["url"] == job["artifact_api_url"]

    with httpx.Client(timeout=5) as http:
        health = http.get(f"{job['artifact_api_url']}/health")
        assert health.status_code == 200
        documents = http.get(
            f"{job['artifact_api_url']}/artifacts/served/documents"
        )
        assert documents.status_code == 200
        assert documents.json()["meta"]["count"] == 2

    stopped = client.delete(f"/servers/{servers[0]['server_id']}", headers=auth())
    assert stopped.status_code == 200
    assert client.get("/servers", headers=auth()).json()["data"] == []
