# Python examples

These scripts use the installed package or the source tree via `uv run`.

| Script | Purpose |
|---|---|
| `compile_from_config.py` | Build an artifact from a YAML config |
| `read_artifact.py` | Read the manifest and collections |
| `search_artifact.py` | Run a lexical query |
| `export_bundle.py` | Create a portable tar.gz bundle |
| `call_build_api.py` | Submit a build to the Build API and poll it |
| `browser_search.html` | Search a local bundle in the browser |

## Build from a config

```bash
export API_KEY=...
uv run python examples/compile_from_config.py --config config.example.yaml
```

## Read and search

```bash
uv run python examples/read_artifact.py --artifact ./artifact
uv run python examples/search_artifact.py --artifact ./artifact "robtóica"
uv run python examples/search_artifact.py --artifact ./artifact "pabell" --mode prefix
uv run python examples/search_artifact.py --artifact ./artifact "robótica" --mode exact
```

The scripts accept either an artifact directory or a `.tar.gz` bundle.

## Export and serve

```bash
uv run python examples/export_bundle.py --artifact ./artifact --output ./artifact.tar.gz
uv run thesaurus artifact-api --artifact ./artifact --port 8000
```

## Build API

```bash
export THESAURUS_BUILD_TOKEN=change-me
uv run thesaurus build-api --output ./artifacts --port 8001
```

In another terminal:

```bash
export THESAURUS_BUILD_TOKEN=change-me
uv run python examples/call_build_api.py \
  --config config.example.yaml \
  --corpus examples/corpus.jsonl \
  --artifact-id demo
```

`call_build_api.py` uses `httpx`, which is installed with the OpenAI client
dependency. If it is missing:

```bash
pip install httpx
```

## Browser

Export a bundle, then serve the repository root:

```bash
python3 -m http.server 8765
```

Open:

```text
http://127.0.0.1:8765/examples/browser_search.html
```

Select the `.tar.gz` bundle and search. No Node, npm, or build step is involved.
