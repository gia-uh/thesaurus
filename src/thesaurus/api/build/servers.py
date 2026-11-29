"""In-process lifecycle for Artifact API instances."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import uvicorn

from thesaurus.api.serve.app import create_serve_app
from thesaurus.api.serve.store import ArtifactStore
from thesaurus.models import ServerInfo


@dataclass
class ManagedServer:
    """A running uvicorn server and its public metadata."""

    info: ServerInfo
    server: uvicorn.Server
    task: asyncio.Task
    store: ArtifactStore


class ServerManager:
    """Start and stop Artifact API instances.

    Servers are separate FastAPI apps in separate uvicorn servers. The Build
    API only owns their lifecycle; it never proxies artifact routes.
    """

    def __init__(
        self, *, host: str = "127.0.0.1", token: str | None = None
    ) -> None:
        self._host = host
        self._token = token
        self._servers: dict[str, ManagedServer] = {}
        self._by_root: dict[str, str] = {}

    def list(self) -> list[ServerInfo]:
        return [
            managed.info
            for managed in sorted(self._servers.values(), key=lambda item: item.info.url)
            if not managed.task.done()
        ]

    async def ensure(self, root: str | Path, port: int = 0) -> ServerInfo:
        """Reuse or start a server for a root.

        A reused server reloads its mounts so an artifact just written to the
        root becomes visible without a restart.
        """
        normalized = str(Path(root).resolve())
        existing_id = self._by_root.get(normalized)
        if existing_id:
            managed = self._servers.get(existing_id)
            if managed is not None and not managed.task.done():
                managed.store.reload()
                managed.info.artifacts = [
                    artifact.artifact_id for artifact in managed.store.list()
                ]
                return managed.info
        return await self.start(normalized, port)

    async def start(self, root: str | Path, port: int = 0) -> ServerInfo:
        """Start a new Artifact API for a root."""
        normalized = str(Path(root).resolve())
        app = create_serve_app(root=normalized, token=self._token)
        config = uvicorn.Config(
            app,
            host=self._host,
            port=port,
            log_level="warning",
            lifespan="on",
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(), name=f"artifact-api-{normalized}")
        deadline = time.monotonic() + 10
        while not server.started:
            if task.done():
                raise RuntimeError(
                    f"artifact API failed to start: {task.exception()!r}"
                )
            if time.monotonic() > deadline:
                server.should_exit = True
                raise TimeoutError("artifact API did not start within 10 seconds")
            await asyncio.sleep(0.05)

        actual_port = port
        if server.servers:
            sockets = server.servers[0].sockets
            if sockets:
                actual_port = sockets[0].getsockname()[1]
        server_id = f"srv-{uuid.uuid4().hex[:12]}"
        info = ServerInfo(
            server_id=server_id,
            url=f"http://{self._host}:{actual_port}",
            root=normalized,
            port=actual_port,
            artifacts=[artifact.artifact_id for artifact in app.state.store.list()],
        )
        self._servers[server_id] = ManagedServer(
            info, server, task, app.state.store
        )
        self._by_root[normalized] = server_id
        return info

    async def stop(self, server_id: str) -> bool:
        """Stop one server."""
        managed = self._servers.pop(server_id, None)
        if managed is None:
            return False
        self._by_root.pop(managed.info.root, None)
        managed.server.should_exit = True
        try:
            await asyncio.wait_for(managed.task, timeout=10)
        except (TimeoutError, asyncio.CancelledError):
            managed.task.cancel()
        return True

    async def stop_all(self) -> None:
        """Stop every managed server."""
        for server_id in list(self._servers):
            await self.stop(server_id)
