# Thesaurus — MVP specification

## 1. Scope

Thesaurus compiles an arbitrary corpus into a self-contained, multilingual
lexical artifact. Construction may call LLMs and embedding models; consumption
must not.

The project delivers two separate planes:

1. **Generation plane** — turns corpus + configuration into an artifact.
2. **Serving plane** — exposes one or more artifacts read-only.

A Python reader library and a CLI are additional surfaces over the generation
plane. The serving plane is HTTP-only, although it is implemented on top of the
same Python reader. A separate `thesaurus_search` package consumes artifacts at
runtime with a lexical index and no models.

### Non-goals for the MVP

- Search, ranking, spell correction, or query understanding inside the
  artifact reader or the Artifact API.
- A review UI or write endpoints on served artifacts.
- Chunking: the generation unit is an existing field.
- Per-field-type generation recipes. A field path is an optional hint, not a
  type taxonomy.
- Cross-artifact joins or a shared concept space across artifacts.
- Incremental or resumable builds.
- Persistent build jobs across restarts.
- Model execution at runtime.

## 2. Surfaces

| Capability | CLI | Python | Build API | Artifact API |
|---|---|---|---|---|
| Compile artifact | `thesaurus build` | `Compiler.build()` | `POST /builds` | — |
| Read artifact | — | `Artifact` | — | `GET /artifacts/...` |
| Search artifact | `thesaurus-search` | `SearchClient` (Python) | — | — |
| Search in browser | — | `SearchClient` (JS) | — | — |
| Launch artifact server | `build --serve`, `artifact-api` | — | `serve: true`, `POST /servers` | — |

The Build API and Artifact API are distinct FastAPI applications. They share the
artifact contract and the compiler/reader code, not routes, ports, tokens, or
process lifecycle.

## 3. Artifact contract

An artifact is a directory identified by `artifact_id`:

```text
{artifact_id}/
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

### Manifest

`manifest.json` records:

- `format_version` (`1.0`)
- `artifact_id`, `created_at`
- source file name, input format, adapter, record count
- source, target, and produced languages
- LLM and embedding model names
- the resolved execution configuration without local file paths
- collection counts
- file names, SHA-256 hashes, and record counts
- non-fatal build warnings

The manifest is the only required entry point. Readers discover collections from
it in future versions; the current reader uses the fixed layout.

### Documents

Original records are preserved. A document carries its id, source language,
fields, provided translations, metadata, and optional source payload.

### Fields

One `FieldRecord` per `(document, path)`:

- stable id `field-{hash}`
- document id and path
- original text and source language
- translated variants keyed by language

Field text is never replaced by a translation. Translations live in
`translations` with their own provenance and review status.

### Forms

Generated retrieval forms are separate from fields:

- `paraphrase`, `query`, `term`, `answer`
- language, text, normalized text
- optional evidence (the source form when translated)
- semantic similarity, diversity, threshold, and rank
- provenance and status

Form ids are content-addressed from field, language, type, and normalized text,
so identical builds produce identical ids.

### Concepts, relations, and links

- `Concept`: id, labels per language, optional definition, provenance, status.
- `Relation`: typed edge between concepts (`equivalent`, `paraphrase`,
  `abbreviation`, `broader`, `narrower`, `related`), weight, context.
- `Link`: weighted edge from a field or form to a concept.

Concepts are deduplicated per language by normalized label. Model-declared
relations are merged; co-occurrence relations are optional and disabled by
default. Duplicate edges keep the highest weight.

### Validation

`thesaurus validate` checks manifest hashes, collection counts, unique ids,
foreign keys, form normalization, and view field paths. Reference errors make an
artifact invalid; soft problems such as empty fields or stale normalization are
warnings. The Build API can use the same report before declaring a build
successful.

### Views and audit

Views are named projections over languages, field paths, form types, relation
types, statuses, and graph depth. The MVP emits `default`, `approved`, and one
`lang-{code}` view per produced language.

Audit events record build start, corpus load, selection counts, graph counts, and
build completion.

## 4. Compilation pipeline

### 4.1 Ingestion

Adapters implement one method:

```python
def read(self, config: CompilerConfig) -> Iterator[Record]
```

- JSON: one object, an array of objects, or an object per line.
- JSONL: one object per line.
- CSV: one row per document; `title__en` columns become translations.

Nested JSON is flattened into dotted paths. Arrays are indexed, joined, or
first-only depending on `input.array_mode`. Reserved paths (id, language,
translations, metadata) never become fields. Non-string leaves become metadata.

### 4.2 Materialization

Every record becomes a document and one field per non-empty path. Empty fields
are skipped with a warning. Duplicate document ids abort the build. Input order
is normalized by document id for deterministic output.

### 4.3 Translation

Strategies:

| Strategy | Pipeline |
|---|---|
| `translate_source` (default) | Translate each source field into every target language, then generate per language. |
| `translate_candidates` | Generate in the source language, translate candidate strings, select per language. |
| `select_then_translate` | Select in the source language, translate selected forms. |

Provided translations are reused and marked with provenance `provided`. Failed
translations produce warnings and skip that language for the field; they do not
abort the build.

Glossaries are optional YAML mappings from source term to per-language
translations:

```yaml
robótica:
  en: robotics
```

`translation.preserve` lists terms the model must not translate.

### 4.4 Context

`context.mode` controls what accompanies the field:

- `field`: field text only.
- `document`: full document, truncated to `context.max_tokens * 4` characters.
- `auto`: full document when it fits; otherwise an extractive summary, sibling
  fields with lexical overlap, metadata, and the optional field id hint.

Context assembly is deterministic. No extra model call is made to summarize.

### 4.5 Generation

One structured LLM call per field and language requests only the enabled
outputs:

- paraphrases (disabled by `forms.paraphrases: 0`)
- realistic search queries (`forms.queries`)
- key terms (`forms.terms`)
- one short answer (`forms.answer`)
- concepts mentioned in the field (`generation.concepts`)
- typed relations between those concepts (`generation.relations`)

Disabled fields are removed from the response schema and prompt. Relations
require concepts. If nothing is enabled, generation is skipped. Concepts and
relations are capped by `max_concepts` and `max_relations`; co-occurrence edges
are opt-in and disabled by default.

The prompt forbids invented facts, dates, prices, and names. Output is cleaned,
deduplicated, length-capped, and never allowed to replace the source field.

### 4.6 Selection

All candidates for a field/language are embedded in one batch against the field
text.

- **Paraphrases and queries** use the configured threshold:
  - `relative`: a percentile of the candidate similarity distribution.
  - `absolute`: a fixed cosine cutoff.
  - `adaptive`: start at `absolute`, lower by `step` toward `floor` until enough
    candidates survive.
- The surviving candidates form a Pareto front on `(similarity, novelty)`,
  where novelty is the distance to the nearest other candidate.
- A greedy max-min rule picks the final forms, balancing similarity and
  diversity. If the front is smaller than the requested count, the next most
  relevant candidates fill the remainder.
- **Terms and answers** use relevance ranking, deduplicated by normalized text.
- Per-type counts come from `forms.*`; zero disables a type.

Embedding failures are warnings: scoring falls back to zero vectors, preserving
generation order instead of aborting the build.

### 4.7 Graph

Concept mentions from every generated field are merged by `(language, normalized
label)`. Relations declared by the model are mapped to concept ids; invalid or
self edges are dropped. Co-occurrence `related` edges are opt-in and off by default. Term forms whose
normalized text equals a concept label are linked to that concept.

### 4.8 Incremental cache

The compiler uses a content-addressed sidecar cache, enabled by default at
`{artifact_parent}/.thesaurus-cache`. It caches:

- translations, keyed by the text batch, context, glossary, preserve list,
  model, prompt version, and semantic config hash;
- generated candidates, keyed by the full generation request, model, prompt
  version, and semantic config hash;
- embeddings, keyed by text and embedding model/endpoint.

Entries are written atomically and read lazily. A corrupt entry is treated as a
miss and rebuilt. Cache I/O errors never fail a build; they are counted and
reported as warnings. The cache is not part of the artifact and can be deleted
at any time.

A fully cached rebuild constructs no model clients and performs no external
calls. Changing a field, its context, the glossary, a prompt version, a model,
or a semantic config parameter invalidates only the affected keys. Prompt
version constants must be bumped whenever prompt text or the output schema
changes.

`cache.enabled` and `cache.path` control the behavior; the CLI exposes
`--cache-dir` and `--no-cache`. `BuildResult.cache` reports hits, misses,
writes, and errors.

### 4.9 Writing

The artifact is written to a temporary sibling directory, hashed, and renamed
into place. A non-empty target is refused unless `output.overwrite` is true.
Failures leave no partial artifact. Collections are sorted by id.

## 5. Serving

### Artifact reader

`Artifact.open(path)` loads the manifest eagerly and each collection on first
access. Collections offer `all`, `get`, `filter`, `where`, and `by`. `bundle`
returns a document with its fields, forms, links, concepts, and relations.

`Artifact.open` accepts a directory or a portable tar.gz bundle. Bundles are
extracted to a temporary directory that is removed by `close()` or the context
manager. The reader is the implementation shared by Python consumers and the
Artifact API. It never writes to the artifact.

### Artifact API

- Mounts one or several artifact directories.
- Exposes manifests, collections, single records, bundles, and tar.gz export.
- Supports filters by model field, pagination, sorting, and nested `group_by`.
- Returns `{data, meta}` for success and `{error: {code, message}}` for errors.
- Optional bearer token or `X-API-Key`.
- `SIGHUP` rescans mounts; there is no reload write endpoint.
- Duplicate artifact ids from different directories are rejected.
- Does not search or rank; `thesaurus_search` is the runtime consumer.

### Build API

- Accepts multipart config + corpus uploads.
- Resolves the artifact id and output path under one root.
- Runs jobs in the background with progress, SSE events, cancellation, and
  result metadata.
- Stores jobs in memory; artifacts are the durable output.
- Can launch and stop Artifact API instances in-process. The launched app is a
  separate FastAPI application on its own port and token.
- Only allows server roots under the configured output root.

## 6. Handoff and deployment

The artifact is the portable unit. Co-located processes can share one directory:

```text
Build API → {output_root}/{artifact_id}/
Artifact API → mounts {output_root}/
Client → artifact_id from Build API, then queries Artifact API
```

For another host, the artifact travels as a tar.gz bundle:

```text
thesaurus export --artifact DIR --output artifact.tar.gz
copy artifact.tar.gz
thesaurus extract --bundle artifact.tar.gz --output DIR
thesaurus artifact-api --artifact DIR
```

`Artifact.open("artifact.tar.gz")` reads a bundle directly when no persistent
extraction is needed. Bundles include the manifest and collections at the
archive root, are validated on export and extract, and reject unsafe member
paths. The target directory for extraction is always explicit.

There is no registry, object storage, or publication service in the MVP. The
tar.gz file is the transport; the extracted directory is what the Artifact API
mounts.

Recommended production posture:

- Artifact API has no model credentials and no write permissions.
- Build API is private and has model credentials; starting it without a token is rejected.
- Artifact API is replicated and read-only; builds do not affect its uptime.
- `serve: true` is disabled in production; Artifact APIs are deployed separately.

## 7. Failure behavior

| Failure | Behavior |
|---|---|
| Empty corpus | Build fails before writing. |
| Duplicate document ids | Build fails before writing. |
| Translation failure for one field/language | Warning; that variant is skipped. |
| Generation failure for one field/language | Warning; no forms for that variant. |
| Embedding failure | Warning; zero-vector fallback. |
| Non-empty output without overwrite | `FileExistsError`; no artifact changes. |
| Cancelled build | `cancelled` status; temporary files cleaned by the writer. |
| Artifact API cannot start from a build | Build succeeds with a warning; no URL. |
| Missing artifact/collection/record | HTTP 404 with an error envelope. |
| Build API started without a token | Startup fails with a configuration error. |
| Invalid filter/sort/group | HTTP 400 with an error envelope. |
| Unknown search mode, view, or negative limit | `ValueError`/`KeyError` from `SearchClient`. |
| Invalid or unsafe artifact bundle | `ValueError`; extraction target is left untouched. |
| Non-empty extraction target without overwrite | `FileExistsError`. |

## 8. Runtime search

Two lexical runtimes consume the same artifact: `thesaurus_search` for Python
and a vanilla JavaScript client under `js/` for the browser. Neither calls an
LLM, an embedding model, or a server. The browser client loads the tar.gz
bundle directly with native gzip + a small TAR reader.

### Modes

| Mode | Behavior |
|---|---|
| `fuzzy` (default) | Exact, prefix, bounded typo correction, and concept expansion |
| `prefix` | Exact and prefix completion, no typos |
| `exact` | Strict token equality only |

Exact search must be requested explicitly. Fuzzy matching is the default because
typos are the common case.

### Index and ranking

The browser client under `js/` uses the same modes, index, ranking, filters, and
explanation model, but reads the tar.gz bundle directly with native
`DecompressionStream("gzip")` and a small TAR parser. It has no npm, Node,
bundler, or dependency.

The Python runtime builds an in-memory inverted index over:

- original field text;
- translated field text;
- generated forms, weighted by type (`query`, `term`, `paraphrase`, `answer`).

Ranking uses BM25 with per-unit weights, phrase boosts, and deterministic
tie-breaking. Each hit reports the exact, prefix, fuzzy, or expansion reason
that produced it.

### Fuzzy and prefix matching

- Prefix uses a sorted vocabulary and a minimum token length of three.
- Fuzzy uses padded character trigrams to generate candidates and bounded
  optimal-string-alignment distance to verify them.
- Tokens of 1–4 characters, numeric tokens, and codes are not fuzzy-expanded.
- Tokens of 5–7 characters allow one edit; longer tokens allow two.
- Each token adds at most a small number of prefix and fuzzy alternatives.
- Terms reached through `equivalent`, `abbreviation`, `paraphrase`, `broader`,
  `narrower`, and `related` relations can expand a fuzzy query.

### Filters and result model

`SearchClient.search` supports language, view, status, field path, and form type
filters, plus limit and offset. Results contain document id, score, language,
matched fields, matched terms, matched forms, per-field reasons, and snippets.
Queries can apply per-field boosts, `min_should_match`, optional stopwords,
configured synonyms, phrase slop, and facets by language, field path, form type,
and status. Results expose `next_offset` and `previous_offset`; the library has
no URL base and does not fabricate HTTP links.

The runtimes do not expose an HTTP service in the MVP. Search evaluation and a
dedicated search service are future work.

## 9. MVP plan

Implemented:

1. Configuration, canonical models, and adapters.
2. Compiler core with translation, generation, context, selection, and graph.
3. Atomic writer and lazy reader.
4. CLI generation and inspection.
5. Build API with jobs and Artifact API lifecycle.
6. Artifact API with filtering, grouping, bundles, auth, and export.
7. Lexical search runtime with fuzzy, prefix, and exact modes.
8. Artifact validation with hashes, counts, ids, and foreign keys.
9. Incremental content-addressed cache for translations, generation, and
   embeddings.
10. Portable tar.gz artifact bundles with direct reading, explicit extraction
    targets, and validation.
11. Vanilla JavaScript browser search from a tar.gz bundle.
12. Deterministic test suite for all layers.

Deferred:

1. Experiments with prompt variants, models, and selection parameters.
2. Review workflow and approved-status promotion.
3. Cross-artifact concept alignment.
4. Runtime search evaluation and a dedicated search HTTP service.
