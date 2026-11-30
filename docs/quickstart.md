# Quickstart

This walkthrough installs Thesaurus, compiles a small corpus, validates the
artifact, searches it, exports it as a bundle, and serves it read-only.

## 1. Install

```bash
pip install thesaurus-ai
# optional HTTP APIs
pip install "thesaurus-ai[api]"
```

For development from source:

```bash
uv sync --extra api
```

Requires Python 3.12+.

## 2. Configure

Create `config.yaml`:

```yaml
input:
  path: corpus.jsonl
  format: jsonl

languages:
  source: es
  targets: [en]

models:
  llm: gpt-4.1-mini
  embedding: text-embedding-3-small
  api_key_env: API_KEY

context:
  mode: auto

forms:
  paraphrases: 2
  queries: 2
  terms: 3
  answer: 1

translation:
  strategy: translate_source

output:
  path: artifact

cache:
  enabled: true
```

`models.base_url` is optional. For a local LM Studio instance, see
[`config.lmstudio.yaml`](../config.lmstudio.yaml) and set
`LMSTUDIO_API_KEY=lm-studio`.

The API key is read from the environment variable named by
`models.api_key_env`. It is never written to the artifact.

## 3. Prepare a corpus

```json
{"id":"doc-1","language":"es","title":"Pabellón de robótica","description":"Robots y drones para exteriores."}
{"id":"doc-2","language":"es","title":"Paneles solares","description":"Energía solar para comunidades."}
```

Fields are the generation unit. There is no chunking. Nested JSON paths are
flattened with dots; CSV and JSON arrays are also supported.

## 4. Build

```bash
export API_KEY=...
thesaurus build --config config.yaml
```

Useful flags:

```bash
thesaurus build --config config.yaml --output ./artifacts/demo
thesaurus build --config config.yaml --overwrite
thesaurus build --config config.yaml --no-cache
```

The build writes a layered artifact and uses the incremental cache. A second
build without changes makes no model calls.

## 5. Validate

```bash
thesaurus validate --artifact ./artifact
thesaurus validate --artifact ./artifact --json
```

Validation checks hashes, counts, unique IDs, foreign keys, form normalization,
and view paths.

## 6. Search

```bash
thesaurus-search query "robtóica" --artifact ./artifact
thesaurus-search query "pabell" --artifact ./artifact --mode prefix
thesaurus-search query "robótica" --artifact ./artifact --mode exact
thesaurus-search stats --artifact ./artifact
```

Fuzzy is the default. Exact search is explicit.

## 7. Export a portable bundle

```bash
thesaurus export --artifact ./artifact --output ./artifact.tar.gz
thesaurus extract --bundle ./artifact.tar.gz --output ./deploy/artifact
```

The tar.gz bundle is the portable artifact. The extraction directory is always
explicit. Read the bundle directly from Python:

```python
from thesaurus import Artifact

with Artifact.open("./artifact.tar.gz") as artifact:
    print(artifact.artifact_id)
```

## 8. Serve read-only

```bash
thesaurus artifact-api --artifact ./deploy/artifact --port 8000
```

```bash
curl http://127.0.0.1:8000/artifacts
curl 'http://127.0.0.1:8000/artifacts/artifact/documents?limit=5'
curl 'http://127.0.0.1:8000/artifacts/artifact/forms?group_by=language,type'
```

Set `THESAURUS_ARTIFACT_TOKEN` to require a bearer token or `X-API-Key`.

## 9. Generate over HTTP

```bash
export THESAURUS_BUILD_TOKEN=change-me
thesaurus build-api --output ./artifacts --port 8001
```

```bash
curl -X POST http://127.0.0.1:8001/builds \
  -H "Authorization: Bearer $THESAURUS_BUILD_TOKEN" \
  -F config=@config.yaml \
  -F corpus=@corpus.jsonl \
  -F artifact_id=demo
```

See [HTTP API](http-api.md) for job polling, SSE, cancellation, and server
management.

## 10. Browser search

The vanilla JS client is in [`../js`](../js/README.md). It loads the tar.gz
bundle directly and requires no npm, Node, or server-side search.

```html
<script type="module">
  import { SearchClient } from "./js/index.js";
  const client = await SearchClient.fromBundle(await fetch("./artifact.tar.gz"));
  console.log(client.search("robtóica"));
</script>
```
