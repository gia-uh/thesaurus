# Changelog

All notable changes to Thesaurus are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project adheres to [Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-11-30

### Added

- Per-type generation control: a zero form count now removes that type from the
  LLM response schema and prompt instead of only filtering its output.
- `generation.concepts` and `generation.relations` switches to omit the graph
  layer and its tokens. Relations require concepts.
- The compiler skips generation entirely when no forms or graph outputs are
  enabled.
- CLI overrides: `--forms-paraphrases`, `--forms-queries`, `--forms-terms`,
  `--forms-answer`, `--concepts/--no-concepts`, and
  `--relations/--no-relations`.
- Empty form/concept/relation/link collections remain valid and searchable in
  the Python and JS runtimes and the Artifact API.
- Graph quality controls: `generation.max_concepts`, `generation.max_relations`,
  and `generation.cooccurrence` (off by default). Deterministic post-processing
  drops duplicate/orphan concepts and relations before graph construction.
- Review workflow with `thesaurus review`, `ReviewDecision`, and
  `apply_reviews`. Decisions write a new artifact, preserve the source, add
  audit events, and validate the result.
- Shared Python/JS conformance fixture and browser checks.
- Search ranking/UX controls: per-field boosts, `min_should_match`, snippets,
  highlight spans, pagination offsets, and language/field-path/form-type/status
  facets in Python and JavaScript.
- Optional query stopwords, synonym expansion, and phrase slop in Python and
  JavaScript, exposed through `thesaurus-search` flags.
- Build API validates the written artifact before marking a job succeeded.
- `SearchClient` supports `close()` and the context-manager protocol for bundle
  extractions.
- `validate_artifact`, `ValidationReport`, and `ValidationIssue` are exported
  from `thesaurus`.
- `py.typed` markers for both Python packages.

## [0.2.0] - 2026-11-30

### Added

- `thesaurus_search` runtime package and `thesaurus-search` CLI.
- In-memory inverted index over fields, translated fields, and generated forms.
- BM25 ranking with phrase boosts and per-field match explanations.
- Fuzzy search by default, with trigram candidates and bounded
  Damerau-Levenshtein matching.
- Explicit `prefix` and `exact` search modes.
- Concept/relation query expansion in fuzzy mode.
- Filters by language, view, status, field path, and form type.
- Deterministic runtime search tests for typos, prefixes, phrases, filters, and
  CLI behavior.
- `thesaurus validate` command for manifest hashes, counts, unique ids, foreign
  keys, form normalization, and view paths.
- Incremental content-addressed build cache for translations, generation, and
  embeddings, enabled by default and configurable with `cache.enabled`,
  `cache.path`, `--cache-dir`, and `--no-cache`.
- Lazy model-client construction so a fully cached rebuild needs no credentials.
- Cache hit/miss/write/error statistics in `BuildResult` and CLI output.
- Portable tar.gz artifact bundles with `thesaurus export` and
  `thesaurus extract`.
- `Artifact.open` support for reading bundles directly from a tar.gz file.
- `Artifact.export_bundle` and `Artifact.extract_bundle`, with validation,
  unsafe-path rejection, and explicit extraction directories.
- Vanilla JavaScript browser search client under `js/`, with native gzip + TAR
  loading, BM25, fuzzy/prefix/exact modes, filters, concept expansion, and a
  browser test page.

## [0.1.0] - 2026-11-28

First public MVP.

### Added

- Offline compiler that turns JSON, JSONL, and CSV corpora into multilingual
  lexical search artifacts.
- Field-level translation strategies: `translate_source`,
  `translate_candidates`, and `select_then_translate`.
- Structured candidate generation for paraphrases, queries, key terms, and
  short answers.
- Deterministic context assembly with `field`, `document`, and `auto` modes.
- Per-form similarity thresholds, Pareto filtering, and greedy max-min
  diversity selection.
- Concepts, typed relations, field/form links, views, and audit events.
- Atomic layered artifact writer with a hashed manifest.
- Lazy Python artifact reader with collections, filters, and document bundles.
- CLI commands: `build`, `inspect`, `build-api`, and `artifact-api`.
- Build API with token auth, jobs, progress, SSE events, cancellation, result
  metadata, and managed Artifact API instances.
- Read-only Artifact API with multi-artifact mounts, filters, pagination,
  nested grouping, bundles, ZIP export, optional auth, and `SIGHUP` reload.
- Optional YAML translation glossary and preserved terms.
- GitHub Actions CI for Python 3.12 and 3.13, plus distribution builds.
- Deterministic test suite using generator, translator, and embedder doubles.

### Known limitations

- No runtime search or ranking; the artifact is consumed by a separate lexical
  search client.
- No review workflow yet; generated forms remain `proposed`.
- No incremental builds, content-addressed reuse, or persistent jobs.
- No cross-host artifact publication; the Build API and Artifact API share a
  filesystem in the MVP.
- Artifact API token authentication is optional.
- In-process Artifact API launch from the Build API is intended for local and
  development use.
