# Search

Thesaurus ships two lexical runtimes over the same artifact:

- `thesaurus_search` for Python;
- a vanilla JavaScript client in `js/` for the browser.

Neither runtime calls a model, an embedding endpoint, or a server. The artifact
API is read-only and does not search.

## Modes

| Mode | Behavior |
|---|---|
| `fuzzy` (default) | Exact + prefix + bounded typo correction + concept expansion |
| `prefix` | Exact + prefix completion, no typos |
| `exact` | Strict token equality only |

Exact search must be requested explicitly.

```bash
thesaurus-search query "robtóica" --artifact ./artifact
thesaurus-search query "pabell" --artifact ./artifact --mode prefix
thesaurus-search query "robótica" --artifact ./artifact --mode exact
```

## Python

```python
from thesaurus_search import SearchClient

client = SearchClient.open("./artifact")
response = client.search("robtóica")

response.total
response.took_ms
response.hits[0].document_id
response.hits[0].score
response.hits[0].fields[0].reasons
response.query_terms
```

Filters:

```python
client.search(
    "robots",
    language="en",
    limit=10,
    view="lang-en",
    statuses={"proposed", "approved"},
    field_paths={"title"},
    form_types={"term", "query"},
    expand=True,
    field_boosts={"title": 2.0},
    facets=["language", "field_path", "form_type", "status"],
    min_should_match=1,
    stopwords={"de", "la"},
    synonyms={"robots": {"drones"}},
    phrase_slop=1,
)
```

Result fields are snake_case in Python: `document_id`, `query_terms`, `took_ms`.

Each field match includes a `snippet`, highlight spans, and the matched terms.
The response can include `facets` by language, field path, form type, and status.
Pagination is exposed as `next_offset` and `previous_offset`; the library has no
URL base, so it does not fabricate HTTP links.

## Browser

```html
<script type="module">
  import { SearchClient } from "./js/index.js";

  const client = await SearchClient.fromBundle(
    await fetch("./artifact.tar.gz")
  );

  const result = client.search("robtóica");
  console.log(result.hits);
</script>
```

```js
const exact = client.search("robótica", { mode: "exact" });
const prefix = client.search("pabell", { mode: "prefix" });
const english = client.search("robotics", { language: "en" });
const boosted = client.search("robots", { fieldBoosts: { title: 2 } });
const faceted = client.search("robots", { facets: ["language"] });
const strict = client.search("robotica solar", { minShouldMatch: 2 });
const fuzzy = client.search("robots", {
  synonyms: { robots: ["drones"] },
  stopwords: ["de"],
  phraseSlop: 1,
});
```

The JS API accepts a `Response`, `Blob`, `ArrayBuffer`, `Uint8Array`, or
`ReadableStream`. It uses native gzip decompression and a small TAR reader; no
npm, Node, bundler, or dependency.

JS result fields are camelCase (`documentId`, `queryTerms`, `tookMs`,
`minShouldMatch`, `fieldBoosts`).

See [`js/README.md`](../js/README.md) for the full JS API.

## Index

The runtime builds an in-memory inverted index over:

- original field text;
- translated field text;
- generated forms, weighted by type:
  - `query` 0.9;
  - `term` 0.85;
  - `paraphrase` 0.75;
  - `answer` 0.6.

Ranking is BM25 with `k1=1.2`, `b=0.75`, field-level aggregation, and phrase
boosts.

## Fuzzy matching

Fuzzy uses:

- padded character trigrams to generate candidates;
- bounded optimal-string-alignment distance to verify them;
- distance 1 for tokens of 5–7 characters;
- distance 2 for longer tokens;
- no fuzzy expansion for tokens of 1–4 characters, digits, or codes;
- a preference for distance-1 candidates when one exists;
- at most 3 fuzzy alternatives per query token.

Prefix search uses the sorted vocabulary and requires at least 3 characters.

## Concept expansion

In fuzzy mode, query tokens that match concept labels can expand through:

- `equivalent`;
- `abbreviation`;
- `paraphrase`;
- `broader`;
- `narrower`;
- `related`.

Expansion is depth-limited and weight-limited. It can add secondary results;
this is the known weak point of the current small-model experiment.

If concepts are disabled in the build config, the artifact has no graph and
search falls back to fields and forms only. If forms are disabled too, search
still indexes the original and translated field text.

Disable it with:

```python
client.search("robotica", expand=False)
```

or:

```bash
thesaurus-search query "robotica" --artifact ./artifact --no-expand
```

## Phrase boost

Quoted phrases are extracted, normalized, and boosted when they occur in a
matched field or form:

```bash
thesaurus-search query '"energia solar"' --artifact ./artifact
```

## Filters

- `language`;
- `statuses`: default `proposed` and `approved`; `rejected` is excluded;
- `field_paths`;
- `form_types`;
- `view`: applies the view's languages, paths, types, statuses, and max depth.
- `field_boosts`: per-path score multipliers.
- `min_should_match`: minimum number of distinct original query tokens that
  must match a document.
- `facets`: `language`, `field_path`, `form_type`, and `status` counts over the
  ranked result set.
- `snippet`: copied from the best matching unit and included per field.
- `highlights`: spans of matched terms inside the snippet.
- `next_offset` / `previous_offset`: page navigation offsets.

## Limitations

- The index is built in memory.
- There is no runtime HTTP search service.
- The Python and JS clients target small and medium artifacts.
- There is no precomputed search index yet.
- Cross-artifact search and cross-language concept alignment are not included.
