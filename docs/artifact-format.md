# Artifact format

An artifact is a directory:

```text
artifact/
  manifest.json
  documents.jsonl
  fields.jsonl
  forms.jsonl
  concepts.jsonl
  relations.jsonl
  links.jsonl
  views.json
  audit.jsonl
```

It is the source of truth. The reader and HTTP APIs add no data and no state.

Collections can be empty when generation is disabled. For example, an artifact
built with all form counts at zero and `generation.concepts: false` has no
forms, concepts, relations, or links, but it still has documents, fields, views,
and audit events.

## manifest.json

Contains:

- `format_version` (`1.0`);
- `artifact_id` and creation time;
- source file name, format, adapter, and record count;
- source, target, and produced languages;
- LLM and embedding model names;
- resolved configuration without local paths;
- collection counts;
- file names, SHA-256 hashes, and record counts;
- non-fatal build warnings.

## documents.jsonl

The original documents:

```json
{
  "id": "doc-1",
  "language": "es",
  "fields": {"title": "...", "description": "..."},
  "translations": {"en": {"title": "..."}},
  "metadata": {},
  "source": null,
  "provenance": {}
}
```

Original fields are preserved. `source` is kept only when configured.

## fields.jsonl

One canonical field per document path:

```json
{
  "id": "field-...",
  "document_id": "doc-1",
  "path": "title",
  "text": "Pabellón de robótica",
  "language": "es",
  "translations": {
    "en": {"text": "Robotics pavilion", "status": "proposed", "provenance": {}}
  }
}
```

Translations never replace the original text.

## forms.jsonl

Generated retrieval forms:

```json
{
  "id": "form-...",
  "field_id": "field-...",
  "document_id": "doc-1",
  "language": "en",
  "type": "query",
  "text": "robotics pavilion",
  "normalized": "robotics pavilion",
  "evidence": null,
  "scores": {
    "semantic_similarity": 0.91,
    "diversity": 0.73,
    "threshold": 0.75,
    "rank": 1
  },
  "provenance": {},
  "status": "proposed"
}
```

Types: `paraphrase`, `query`, `term`, `answer`.

## concepts.jsonl

```json
{
  "id": "concept-...",
  "labels": {"es": ["robótica"], "en": ["robotics"]},
  "definition": "..." ,
  "provenance": {},
  "status": "proposed"
}
```

Concepts are deduplicated per language by normalized label.

## relations.jsonl

```json
{
  "id": "rel-...",
  "source_id": "concept-...",
  "target_id": "concept-...",
  "type": "related",
  "weight": 1.0,
  "context": "field-...",
  "provenance": {},
  "status": "proposed"
}
```

Types: `equivalent`, `paraphrase`, `abbreviation`, `broader`, `narrower`,
`related`.

## links.jsonl

```json
{
  "id": "link-...",
  "source_type": "field",
  "source_id": "field-...",
  "target_id": "concept-...",
  "weight": 1.0,
  "provenance": {},
  "status": "proposed"
}
```

`source_type` is `field` or `form`.

## views.json

A JSON list of named projections:

```json
{
  "id": "lang-en",
  "languages": ["en"],
  "field_paths": null,
  "form_types": null,
  "relation_types": null,
  "statuses": ["proposed", "approved"],
  "max_depth": 1,
  "weights": {}
}
```

The builder emits `default`, `approved`, and `lang-{code}` views.

## audit.jsonl

Build events such as `build_started`, `corpus_loaded`, `forms_selected`,
`graph_built`, and `build_finished`.

## IDs and status

- Document IDs come from the corpus.
- Field IDs are content-addressed from document ID and path.
- Form IDs are content-addressed from field, language, type, and normalized text.
- Concept IDs are content-addressed from language and normalized label.
- Relation and link IDs are content-addressed from their endpoints and type.
- Status is `proposed`, `approved`, or `rejected`.

## Portable bundle

A bundle is a tar.gz with the artifact files at the archive root:

```bash
thesaurus export --artifact artifact --output artifact.tar.gz
thesaurus extract --bundle artifact.tar.gz --output ./deploy/artifact
```

It is validated on export and extraction. Extraction rejects unsafe paths,
symlinks, hardlinks, devices, duplicate members, and bundles without
`manifest.json`.

`Artifact.open("artifact.tar.gz")` extracts to a temporary directory that is
removed by `close()` or the context manager.

## Validation

```bash
thesaurus validate --artifact ./artifact
```

Checks include:

- manifest readability and `format_version`;
- file hashes and manifest counts;
- unique IDs per collection;
- field → document, form → field/document, relation endpoints, link endpoints;
- form normalization;
- view field paths.

Errors make the artifact invalid; empty fields, stale normalization, empty
concepts, and self relations are warnings.
