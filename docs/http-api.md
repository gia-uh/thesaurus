# HTTP API

The project has two separate applications:

| Application | Purpose | Default | Writes |
|---|---|---|---|
| Build API | Run compiler jobs | `:8001` | Yes |
| Artifact API | Serve artifacts | `:8000` | No |

They have separate routes, OpenAPI documents, auth, and lifecycle. The Build API
does not proxy artifact routes.

Responses use:

```json
{"data": ...}
```

with optional `meta`. Errors use:

```json
{"error": {"code": "invalid_filter", "message": "..."}}
```

## Build API

Start:

```bash
export THESAURUS_BUILD_TOKEN=change-me
thesaurus build-api --output ./artifacts --port 8001
```

Auth is required:

```http
Authorization: Bearer <token>
```

or:

```http
X-API-Key: <token>
```

### Create a build

```bash
curl -X POST http://127.0.0.1:8001/builds \
  -H "Authorization: Bearer $THESAURUS_BUILD_TOKEN" \
  -F config=@config.yaml \
  -F corpus=@corpus.jsonl \
  -F artifact_id=demo \
  -F overwrite=false \
  -F serve=false
```

Returns `202` with a job:

```json
{
  "data": {
    "build_id": "bld-...",
    "status": "queued",
    "links": {
      "self": "/builds/bld-...",
      "events": "/builds/bld-.../events",
      "result": "/builds/bld-.../result"
    }
  }
}
```

`serve=true` asks the Build API to start an in-process Artifact API for the
output root and return `artifact_api_url`.

Generation selection is part of the uploaded config: form counts, `concepts`,
and `relations`. The Build API does not have separate generation flags; the
config is the contract.

### Job endpoints

| Endpoint | Purpose |
|---|---|
| `GET /builds` | List jobs |
| `GET /builds/{id}` | Status, phase, progress, counts, warnings |
| `GET /builds/{id}/events` | Server-sent progress events |
| `GET /builds/{id}/result` | Artifact path, manifest, counts, cache, duration |
| `POST /builds/{id}/cancel` | Cancel a queued or running job |
| `DELETE /builds/{id}` | Cancel and remove the job plus uploads |

```bash
curl http://127.0.0.1:8001/builds/$BUILD_ID \
  -H "Authorization: Bearer $THESAURUS_BUILD_TOKEN"
```

SSE:

```bash
curl -N http://127.0.0.1:8001/builds/$BUILD_ID/events \
  -H "Authorization: Bearer $THESAURUS_BUILD_TOKEN"
```

### Managed Artifact APIs

| Endpoint | Purpose |
|---|---|
| `POST /servers` | Start an Artifact API for a directory under the output root |
| `GET /servers` | List managed instances |
| `DELETE /servers/{id}` | Stop one |

```json
{"root": "/srv/thesaurus/artifacts", "port": 0}
```

This is a local/development convenience. In production, run the Artifact API
separately against the same artifact root.

## Artifact API

Start:

```bash
thesaurus artifact-api --scan ./artifacts --port 8000
# or explicit mounts
thesaurus artifact-api \
  --artifact ./artifacts/feria-2026 \
  --artifact ./artifacts/feria-2025 \
  --port 8000
```

Optional auth:

```bash
export THESAURUS_ARTIFACT_TOKEN=change-me
```

```http
Authorization: Bearer <token>
```

or `X-API-Key`.

### Endpoints

| Endpoint | Returns |
|---|---|
| `GET /artifacts` | Mounted artifact summaries |
| `GET /artifacts/{id}` | Manifest |
| `GET /artifacts/{id}/documents` | Documents |
| `GET /artifacts/{id}/documents/{doc_id}` | One document |
| `GET /artifacts/{id}/documents/{doc_id}/bundle` | Document + fields + forms + concepts + relations |
| `GET /artifacts/{id}/fields` | Fields |
| `GET /artifacts/{id}/forms` | Generated forms |
| `GET /artifacts/{id}/concepts` | Concepts |
| `GET /artifacts/{id}/relations` | Relations |
| `GET /artifacts/{id}/links` | Field/form → concept links |
| `GET /artifacts/{id}/views` | Views |
| `GET /artifacts/{id}/audit` | Audit events |
| `GET /artifacts/{id}/export` | tar.gz bundle of the artifact |

### Filters and pagination

Every collection endpoint supports:

- filters by model field, for example `language=en`, `type=query`,
  `status=proposed`, `document_id=doc-1`;
- `limit`, default 100, max 1000;
- `offset`;
- `sort` and `order`;
- `group_by` with comma-separated fields.

```bash
curl 'http://127.0.0.1:8000/artifacts/artifact/forms?language=en&type=term&limit=20'
curl 'http://127.0.0.1:8000/artifacts/artifact/forms?group_by=language,type'
```

Grouped response:

```json
{
  "data": {
    "es": {"query": [], "term": []},
    "en": {"query": [], "term": []}
  },
  "meta": {
    "count": 153,
    "returned": 100,
    "limit": 100,
    "offset": 0,
    "group_by": ["language", "type"]
  }
}
```

### Document bundle

```bash
curl 'http://127.0.0.1:8000/artifacts/artifact/documents/doc-1/bundle'
curl 'http://127.0.0.1:8000/artifacts/artifact/documents/doc-1/bundle?include=fields,forms'
```

### Export

```bash
curl -o artifact.tar.gz \
  http://127.0.0.1:8000/artifacts/artifact/export
```

### Reload

Send `SIGHUP` to the Artifact API process to rescan mounts. There is no write or
reload endpoint.

## Health

Both APIs expose public `GET /health`.
