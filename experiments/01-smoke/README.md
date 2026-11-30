# Smoke experiment

This experiment runs the real compiler and both search runtimes against a small
local LM Studio setup.

## Setup

```bash
export LMSTUDIO_API_KEY=lm-studio
```

LM Studio must have loaded:

- `nvidia-nemotron-3.5-bolt-e4b-4gb`
- `text-embedding-nomic-embed-text-v1.5-embedding`

at `http://127.0.0.1:1234/v1`.

## Run

From this directory:

```bash
uv run --project ../.. thesaurus build --config config.yaml
uv run --project ../.. thesaurus validate --artifact artifact
uv run --project ../.. python evaluate.py
uv run --project ../.. thesaurus export --artifact artifact --output artifact.tar.gz
```

Cached rebuild:

```bash
uv run --project ../.. thesaurus build --config config.yaml --output artifact-cached
```

Browser smoke test, from the repository root:

```bash
python3 -m http.server 8766
```

Open:

```text
http://127.0.0.1:8766/experiments/01-smoke/browser-smoke.html
```

The page loads `artifact.tar.gz`, runs three queries, and reports `PASS` or
`FAIL`.

## Files

- `corpus.jsonl`: 8 synthetic Spanish documents.
- `config.yaml`: LM Studio models and contained generation settings.
- `queries.json`: curated exact, typo, semantic, phrase, and English queries.
- `evaluate.py`: query metrics and `results.json`.
- `browser-smoke.html`: vanilla JS bundle smoke test.
- `results.md`: observed results and findings.

Artifacts, caches, logs, and bundles are generated locally and ignored by git.
