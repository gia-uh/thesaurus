# Thesaurus

Thesaurus is an offline compiler that turns arbitrary corpora into multilingual
lexical search artifacts.

LLMs and embeddings are used only at build time. The resulting artifact is
self-contained: a lexical search runtime can load it without models, embeddings,
or network access.

## Pipeline

```text
JSON / JSONL / CSV
        |
        v
  input adapter ---> canonical Record
        |
        v
    compiler
      - translate source fields
      - generate candidates per language
      - filter by similarity threshold
      - select with a Pareto front
      - build concepts and relations
      - write a layered artifact
        |
        v
    artifact/
      manifest.json
      documents.jsonl
      fields.jsonl
      forms.jsonl
      concepts.jsonl
      relations.jsonl
      views.json
      audit.jsonl
```

The artifact is the source of truth. A read-only REST API can mount it, but
consumers can also read the JSON/JSONL files directly.

## Status

Early scaffold:

- [x] Execution configuration
- [x] Canonical record model
- [x] JSON/JSONL adapter
- [x] CSV adapter
- [x] Adapter registry
- [ ] Generation and selection pipeline
- [ ] Graph layer
- [ ] Artifact writer
- [ ] Read-only API

## Install

```bash
uv sync
```

For the optional API:

```bash
uv sync --extra api
```

## Inspect a corpus

```bash
uv run thesaurus inspect --config config.example.yaml --limit 5
```

## Configuration

See `config.example.yaml`. API keys are read from the environment and are never
written to the artifact.
