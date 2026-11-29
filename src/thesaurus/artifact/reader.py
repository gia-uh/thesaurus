"""Read-only access to a compiled artifact."""

from __future__ import annotations

import contextlib
import json
import shutil
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, TypeVar, cast

from pydantic import BaseModel, ValidationError

from thesaurus.models import (
    AuditEvent,
    Bundle,
    Concept,
    Document,
    FieldRecord,
    Form,
    Link,
    Manifest,
    Relation,
    View,
)
from thesaurus.types import LinkSourceType

T = TypeVar("T", bound=BaseModel)

COLLECTIONS: dict[str, type[BaseModel]] = {
    "documents": Document,
    "fields": FieldRecord,
    "forms": Form,
    "concepts": Concept,
    "relations": Relation,
    "links": Link,
    "views": View,
    "audit": AuditEvent,
}


class Collection[T: BaseModel]:
    """A lazily loaded artifact collection with an id index."""

    def __init__(self, path: Path, model: type[T]) -> None:
        self.path = path
        self.model = model
        self._items: list[T] | None = None
        self._by_id: dict[str, T] | None = None
        self._by_field: dict[str, dict[object, list[T]]] = {}
        self._lock = threading.RLock()

    def _load(self) -> list[T]:
        with self._lock:
            if self._items is not None:
                return self._items
            return self._read()

    def _read(self) -> list[T]:
        items: list[T] = []
        if self.path.suffix == ".jsonl":
            with self.path.open("r", encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        items.append(self.model.model_validate_json(line))
                    except ValidationError as exc:
                        raise ValueError(
                            f"invalid record in {self.path.name} line {number}: {exc}"
                        ) from exc
        else:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError(f"{self.path.name} must contain a list")
            items = [self.model.model_validate(item) for item in raw]
        self._items = items
        self._by_id = {cast(Any, item).id: item for item in items}
        return items

    def all(self) -> list[T]:
        """Return every record."""
        return list(self._load())

    def get(self, record_id: str) -> T | None:
        """Return one record by id."""
        self._load()
        assert self._by_id is not None
        return self._by_id.get(record_id)

    def filter(self, **values: object) -> list[T]:
        """Return records whose fields equal the given values."""
        items = [item for item in self._load() if _matches(item, values)]
        return items

    def where(self, predicate: Callable[[T], bool]) -> list[T]:
        """Return records matching a predicate."""
        return [item for item in self._load() if predicate(item)]

    def by(self, field: str) -> dict[object, list[T]]:
        """Group records by one field."""
        index = self._by_field.get(field)
        if index is None:
            index = {}
            for item in self._load():
                key = getattr(item, field, None)
                index.setdefault(key, []).append(item)
            self._by_field[field] = index
        return index

    def __iter__(self) -> Iterator[T]:
        return iter(self._load())

    def __len__(self) -> int:
        return len(self._load())


class Artifact:
    """A compiled artifact opened for reading.

    The manifest is loaded eagerly; every other collection is loaded on first
    use. The reader never writes to the artifact directory.
    """

    def __init__(
        self,
        path: Path,
        *,
        origin: Path | None = None,
        temporary: bool = False,
    ) -> None:
        self.path = Path(path)
        self._origin = origin
        self._temporary = temporary
        self._closed = False
        self._manifest: Manifest | None = None
        self._collections: dict[str, Collection] = {}
        self._init_collections()

    @classmethod
    def open(cls, path: str | Path, *, validate_bundle: bool = True) -> Artifact:
        """Open an artifact directory or a portable tar.gz bundle.

        Bundles are extracted into a temporary directory that is removed by
        ``close()`` or when the object is garbage-collected.
        """
        source = Path(path)
        if source.is_file():
            from thesaurus.artifact.bundle import extract_bundle

            temporary = Path(tempfile.mkdtemp(prefix="thesaurus-bundle-"))
            try:
                extract_bundle(
                    source,
                    temporary,
                    overwrite=True,
                    validate=validate_bundle,
                )
                artifact = cls(temporary, origin=source, temporary=True)
                _ = artifact.manifest
                return artifact
            except Exception:
                shutil.rmtree(temporary, ignore_errors=True)
                raise
        artifact = cls(source)
        _ = artifact.manifest
        return artifact

    @property
    def origin(self) -> Path:
        """The directory or bundle this artifact was opened from."""
        return self._origin or self.path

    def export_bundle(
        self,
        target: str | Path,
        *,
        overwrite: bool = False,
        validate: bool = True,
    ) -> Path:
        """Write this artifact as a portable tar.gz bundle."""
        from thesaurus.artifact.bundle import export_bundle

        return export_bundle(
            self.path,
            target,
            overwrite=overwrite,
            validate=validate,
        )

    @staticmethod
    def extract_bundle(
        bundle: str | Path,
        target: str | Path,
        *,
        overwrite: bool = False,
        validate: bool = True,
    ) -> Path:
        """Extract a bundle into a chosen directory."""
        from thesaurus.artifact.bundle import extract_bundle

        return extract_bundle(
            bundle,
            target,
            overwrite=overwrite,
            validate=validate,
        )

    def close(self) -> None:
        """Remove the temporary extraction directory, if any."""
        if self._temporary and not self._closed:
            shutil.rmtree(self.path, ignore_errors=True)
            self._closed = True

    def __enter__(self) -> Artifact:
        return self

    def __exit__(self, *_args) -> None:
        self.close()

    def __del__(self) -> None:
        with contextlib.suppress(Exception):
            self.close()

    def reload(self) -> None:
        """Drop cached collections and re-read the manifest."""
        self._manifest = None
        self._init_collections()

    def _init_collections(self) -> None:
        self._collections = {
            name: Collection(self.path / _filename(name), model)
            for name, model in COLLECTIONS.items()
        }

    @property
    def manifest(self) -> Manifest:
        """The artifact manifest."""
        if self._manifest is None:
            path = self.path / "manifest.json"
            if not path.is_file():
                raise FileNotFoundError(f"not an artifact directory: {self.path}")
            try:
                self._manifest = Manifest.model_validate_json(
                    path.read_text(encoding="utf-8")
                )
            except ValidationError as exc:
                raise ValueError(f"invalid manifest in {self.path}: {exc}") from exc
        return self._manifest

    @property
    def artifact_id(self) -> str:
        return self.manifest.artifact_id

    @property
    def documents(self) -> Collection[Document]:
        return self._collections["documents"]  # type: ignore[return-value]

    @property
    def fields(self) -> Collection[FieldRecord]:
        return self._collections["fields"]  # type: ignore[return-value]

    @property
    def forms(self) -> Collection[Form]:
        return self._collections["forms"]  # type: ignore[return-value]

    @property
    def concepts(self) -> Collection[Concept]:
        return self._collections["concepts"]  # type: ignore[return-value]

    @property
    def relations(self) -> Collection[Relation]:
        return self._collections["relations"]  # type: ignore[return-value]

    @property
    def links(self) -> Collection[Link]:
        return self._collections["links"]  # type: ignore[return-value]

    @property
    def views(self) -> Collection[View]:
        return self._collections["views"]  # type: ignore[return-value]

    @property
    def audit(self) -> Collection[AuditEvent]:
        return self._collections["audit"]  # type: ignore[return-value]

    def collection(self, name: str) -> Collection:
        """Return a collection by its artifact name."""
        try:
            return self._collections[name]
        except KeyError as exc:
            raise KeyError(f"unknown collection: {name}") from exc

    def bundle(
        self, document_id: str, include: set[str] | None = None
    ) -> Bundle | None:
        """Return a document and its generated neighborhood."""
        document = self.documents.get(document_id)
        if document is None:
            return None
        include = include or {"fields", "forms", "concepts", "relations", "links"}
        fields = self.fields.filter(document_id=document_id)
        forms = self.forms.filter(document_id=document_id)

        source_ids = {field.id for field in fields} | {form.id for form in forms}
        links = [
            link
            for link in self.links.all()
            if link.source_id in source_ids
            and link.source_type in {LinkSourceType.FIELD, LinkSourceType.FORM}
        ]
        concept_ids = {link.target_id for link in links}
        concepts = [
            concept for concept in self.concepts.all() if concept.id in concept_ids
        ]
        relations = [
            relation
            for relation in self.relations.all()
            if relation.source_id in concept_ids or relation.target_id in concept_ids
        ]

        return Bundle(
            document=document,
            fields=fields if "fields" in include else [],
            forms=forms if "forms" in include else [],
            concepts=concepts if "concepts" in include else [],
            relations=relations if "relations" in include else [],
            links=links if "links" in include else [],
        )


def _filename(collection: str) -> str:
    return f"{collection}.json" if collection == "views" else f"{collection}.jsonl"


def _matches(item: BaseModel, values: dict[str, object]) -> bool:
    for field, expected in values.items():
        actual = getattr(item, field, None)
        if actual is None or actual != expected:
            return False
    return True
