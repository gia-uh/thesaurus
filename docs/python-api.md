# Python API

## Compile

```python
import asyncio

from thesaurus import Compiler, load_config

config = load_config("config.yaml")
result = asyncio.run(Compiler(config).build())

print(result.artifact_id)
print(result.path)
print(result.counts)
print(result.warnings)
print(result.cache)
```

`Compiler.build()` returns a `BuildResult`. The artifact is written atomically;
a failed build leaves no partial artifact.

### Compile explicit records

Useful for tests, APIs, or in-memory data:

```python
import asyncio

from thesaurus import compile_records, load_config
from thesaurus.models import Record

records = [
    Record(
        id="doc-1",
        language="es",
        fields={"title": "Robótica y drones"},
    )
]

config = load_config("config.yaml")
result = asyncio.run(compile_records(records, config))
```

`input.path` is not used when records are passed explicitly.

### Inject model services

`Compiler` accepts construction-time services implementing the protocols in
`thesaurus.compiler.services`:

```python
compiler = Compiler(
    config,
    generator=my_generator,
    translator=my_translator,
    embedder=my_embedder,
)
```

This is how the test suite runs without network access.

## Read an artifact

```python
from thesaurus import Artifact

artifact = Artifact.open("./artifact")

artifact.manifest
artifact.artifact_id
artifact.origin

artifact.documents.all()
artifact.documents.get("doc-1")
artifact.fields.filter(document_id="doc-1")
artifact.forms.filter(language="en", type="query")
artifact.forms.where(lambda form: form.status == "proposed")
artifact.forms.by("language")
artifact.concepts.get("concept-...")
artifact.relations.filter(source_id="concept-...")
artifact.links.filter(source_type="field")
artifact.views.get("lang-en")
artifact.audit.all()
```

Collections are lazy and indexed by ID on first access.

### Document bundle

`bundle` is the document neighborhood, not the portable artifact bundle:

```python
bundle = artifact.bundle("doc-1", include={"fields", "forms", "concepts"})
if bundle is not None:
    print(bundle.document)
    print(bundle.fields)
    print(bundle.forms)
```

## Read a portable bundle

`Artifact.open` accepts a directory or a tar.gz bundle:

```python
from thesaurus import Artifact

with Artifact.open("./artifact.tar.gz") as artifact:
    print(artifact.artifact_id)
    print(artifact.forms.filter(language="es"))

# Cleanup happens at context exit.
```

Explicit extraction into a chosen directory:

```python
from thesaurus import Artifact

Artifact.extract_bundle("./artifact.tar.gz", "./deploy/artifact")
artifact = Artifact.open("./deploy/artifact")
```

Export:

```python
artifact.export_bundle("./backup.tar.gz", overwrite=True)
```

## Validate

```python
from thesaurus import validate_artifact

report = validate_artifact("./artifact")
print(report.valid)
for issue in report.issues:
    print(issue.level, issue.code, issue.message)
```

`report.errors` and `report.warnings` are filtered helpers.

## Review

```python
from thesaurus.review import ReviewDecision, apply_reviews

report = apply_reviews(
    "./artifact",
    [
        ReviewDecision(
            target_type="form",
            target_id="form-...",
            status="approved",
            reviewer="alice",
            note="good",
        )
    ],
    "./artifact-reviewed",
)
```

The source is unchanged. See [Review](review.md).

## Search

```python
from thesaurus_search import SearchClient, SearchMode, SearchPolicy

with SearchClient.open("./artifact") as client:
    print(client.stats)
    fuzzy = client.search("robtóica")
    prefix = client.search("pabell", mode=SearchMode.PREFIX)
    exact = client.search("robótica", mode=SearchMode.EXACT)

    print(fuzzy.hits[0].document_id)
    print(fuzzy.hits[0].score)
    print(fuzzy.hits[0].fields[0].reasons)
    print(fuzzy.query_terms)
    print(fuzzy.took_ms)
```

`SearchClient` releases a bundle extraction at context exit.

Filters:

```python
from thesaurus.types import Status

response = client.search(
    "robots",
    language="en",
    limit=10,
    offset=0,
    view="lang-en",
    statuses={Status.PROPOSED, Status.APPROVED},
    field_paths={"title"},
    form_types={"term", "query"},
    expand=True,
    min_score=0.0,
    field_boosts={"title": 2.0},
    facets=["language", "field_path", "form_type", "status"],
    min_should_match=1,
    stopwords={"de", "la"},
    synonyms={"robots": {"drones"}},
    phrase_slop=1,
)
```

Policy:

```python
policy = SearchPolicy(
    max_edits=2,
    min_similarity=0.75,
    max_prefix_terms=6,
    max_fuzzy_terms=3,
    phrase_boost=1.5,
)
client = SearchClient.open("./artifact", policy=policy)
```

The Python response uses snake_case fields (`document_id`, `query_terms`,
`took_ms`). The JavaScript client uses camelCase.

## Browser client

The JS API is documented in [`js/README.md`](../js/README.md). It consumes the
same tar.gz bundle and requires no server or model.
