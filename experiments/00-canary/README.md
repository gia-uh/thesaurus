# Canary experiment

Two documents, one field, one target language. This validates the LM Studio
connection, structured generation, translation, embeddings, the artifact writer,
validation, and the cache before running the larger smoke test.

Run sequentially, one build at a time:

```bash
export LMSTUDIO_API_KEY=lm-studio
cd experiments/00-canary
uv run thesaurus build --config config.yaml
uv run thesaurus validate --artifact artifact
uv run thesaurus-search query "robotica" --artifact artifact
```
