"""Artifact API: read-only serving."""

from thesaurus.api.serve.app import create_serve_app
from thesaurus.api.serve.store import ArtifactStore

__all__ = ["ArtifactStore", "create_serve_app"]
