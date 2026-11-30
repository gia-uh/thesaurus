# Review and approval

Review belongs to the generation plane. The served artifact is never mutated:
`thesaurus review` reads a source artifact, applies decisions, and writes a new
artifact directory.

## Decisions

`reviews.json` is a list:

```json
[
  {
    "target_type": "form",
    "target_id": "form-...",
    "status": "approved",
    "reviewer": "alice",
    "note": "good result"
  },
  {
    "target_type": "form",
    "target_id": "form-...",
    "status": "rejected",
    "reviewer": "alice",
    "note": "off-topic"
  }
]
```

Supported target types:

- `form`;
- `concept`;
- `relation`;
- `link`.

Only `approved` and `rejected` are valid review statuses.

## CLI

```bash
thesaurus review \
  --artifact ./artifact \
  --decisions ./reviews.json \
  --output ./artifact-reviewed
```

Options:

| Option | Meaning |
|---|---|
| `--artifact PATH` | Source artifact directory or tar.gz bundle |
| `--decisions FILE` | JSON decision list |
| `--output DIR` | New artifact directory |
| `--overwrite` | Replace a non-empty output |
| `--json` | Print the full report |

The source and output must be different paths.

## Behavior

- The source artifact is not modified.
- Every decision updates the target status.
- Unknown IDs fail the whole operation.
- Conflicting decisions for the same ID fail the operation.
- Audit events `review_approved` and `review_rejected` are appended.
- The new artifact is validated before returning.
- On validation failure, the reviewed output is removed.

## Python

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
        )
    ],
    "./artifact-reviewed",
)
print(report.applied, report.valid)
```

## Search and serving

Approved forms are included in the default search status set. Rejected forms are
excluded unless explicitly requested:

```python
client.search("robots", statuses={"rejected"})
```

The `approved` view becomes useful once a reviewed artifact is served:

```bash
thesaurus artifact-api --artifact ./artifact-reviewed --port 8000
```

```http
GET /artifacts/artifact/forms?status=approved
```

Review is not exposed through the Artifact API; that API remains read-only.
