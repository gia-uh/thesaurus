# CLI reference

Two console commands are installed:

- `thesaurus`: compiler, validation, bundles, and HTTP services.
- `thesaurus-search`: lexical runtime search.

## thesaurus

```text
thesaurus {inspect,build,validate,export,extract,build-api,artifact-api}
```

### inspect

Read a corpus and print canonical records as JSON lines.

```bash
thesaurus inspect --config config.yaml --limit 5
```

### build

Compile a corpus into an artifact.

```bash
thesaurus build --config config.yaml
```

| Option | Meaning |
|---|---|
| `--config PATH` | Execution config; required |
| `--output DIR` | Artifact directory override |
| `--artifact-id ID` | Artifact ID override |
| `--overwrite` | Replace a non-empty artifact |
| `--forms-paraphrases N` | Override `forms.paraphrases`; 0 disables it |
| `--forms-queries N` | Override `forms.queries`; 0 disables it |
| `--forms-terms N` | Override `forms.terms`; 0 disables it |
| `--forms-answer N` | Override `forms.answer`; 0 disables it |
| `--concepts/--no-concepts` | Enable/disable concept generation |
| `--relations/--no-relations` | Enable/disable relation generation; requires concepts |
| `--cache-dir DIR` | Incremental cache directory |
| `--no-cache` | Disable the cache |
| `--serve` | Start the Artifact API after building |
| `--host HOST` | Artifact API host when serving |
| `--port PORT` | Artifact API port when serving |
| `--token-env NAME` | Env var for the Artifact API token |
| `--quiet` | Suppress progress output |

Build output is JSON on stdout; progress is on stderr.

### validate

```bash
thesaurus validate --artifact ./artifact
thesaurus validate --artifact ./artifact --json
```

Exit code is `0` when valid and `1` when errors are found. Warnings do not make
an artifact invalid.

### export

```bash
thesaurus export --artifact ./artifact --output ./artifact.tar.gz
```

| Option | Meaning |
|---|---|
| `--artifact DIR` | Artifact directory |
| `--output FILE` | Bundle file to create |
| `--overwrite` | Replace an existing bundle |
| `--no-validate` | Skip validation before export |

The bundle is a tar.gz with the artifact files at the archive root.

### extract

```bash
thesaurus extract --bundle ./artifact.tar.gz --output ./deploy/artifact
```

| Option | Meaning |
|---|---|
| `--bundle FILE` | Artifact tar.gz bundle |
| `--output DIR` | Directory to create |
| `--overwrite` | Replace a non-empty target |
| `--no-validate` | Skip validation after extraction |

Extraction rejects unsafe paths, symlinks, devices, duplicates, and bundles
without `manifest.json`.

### review

Apply review decisions and write a new artifact:

```bash
thesaurus review \
  --artifact ./artifact \
  --decisions ./reviews.json \
  --output ./artifact-reviewed
```

| Option | Meaning |
|---|---|
| `--artifact PATH` | Source artifact or bundle |
| `--decisions FILE` | JSON decision list |
| `--output DIR` | Reviewed artifact directory |
| `--overwrite` | Replace a non-empty output |
| `--json` | Print the full report |

See [Review](review.md).

### build-api

Start the token-protected generation service.

```bash
export THESAURUS_BUILD_TOKEN=change-me
thesaurus build-api --output ./artifacts --port 8001
```

| Option | Meaning |
|---|---|
| `--output DIR` | Artifact root |
| `--host HOST` | Bind host |
| `--port PORT` | Bind port |
| `--max-concurrent-builds N` | Concurrent compiler jobs |
| `--temp-root DIR` | Upload/temp directory |
| `--token-env NAME` | Build API token env var |
| `--artifact-host HOST` | Host for launched Artifact APIs |
| `--artifact-port PORT` | Port for launched Artifact APIs; 0 is ephemeral |
| `--artifact-token-env NAME` | Token env var for launched Artifact APIs |

Without a token in the selected environment variable, the Build API refuses to
start.

### artifact-api

Start the read-only serving service.

```bash
thesaurus artifact-api --scan ./artifacts --port 8000
```

| Option | Meaning |
|---|---|
| `--scan DIR` | Root containing artifact directories |
| `--artifact DIR` | Explicit artifact directory; repeatable |
| `--host HOST` | Bind host |
| `--port PORT` | Bind port |
| `--token-env NAME` | Artifact API token env var |

`SIGHUP` rescans mounts.

## thesaurus-search

```text
thesaurus-search {query,stats}
```

### query

```bash
thesaurus-search query "robtóica" --artifact ./artifact
thesaurus-search query "pabell" --artifact ./artifact --mode prefix
thesaurus-search query "robótica" --artifact ./artifact --mode exact
```

| Option | Meaning |
|---|---|
| `--artifact DIR` | Artifact directory; required |
| `--mode MODE` | `fuzzy` (default), `prefix`, `exact` |
| `--language LANG` | Restrict results by language |
| `--limit N` | Page size; default 10 |
| `--offset N` | Page offset |
| `--view NAME` | Apply an artifact view |
| `--status STATUS` | Allow a review status; repeatable |
| `--expand/--no-expand` | Enable/disable concept expansion in fuzzy mode |
| `--stopword WORD` | Remove a query token; repeatable |
| `--synonym TOKEN=SYNONYM` | Add a query synonym; repeatable |
| `--phrase-slop N` | Allow N extra tokens between phrase tokens |
| `--field-boost PATH=WEIGHT` | Boost scores from a field path; repeatable |
| `--facet NAME` | Add a facet: language, field_path, form_type, status |
| `--min-should-match N` | Require N distinct query tokens |
| `--json` | Print the full response |

### stats

```bash
thesaurus-search stats --artifact ./artifact
thesaurus-search stats --artifact ./artifact --json
```
