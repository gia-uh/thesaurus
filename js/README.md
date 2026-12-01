# Thesaurus browser search

Vanilla JavaScript search client for Thesaurus artifacts. It loads a
`tar.gz` bundle directly in the browser and searches it without a server, npm,
Node, a bundler, or any dependency.

## Requirements

- A modern browser with `DecompressionStream("gzip")` support.
- A `.tar.gz` bundle produced by:

```bash
thesaurus export --artifact ./artifacts/feria-2026 \
  --output ./feria-2026.tar.gz
```

## Use

Serve the `js/` directory as static files and import it from an ES module:

```html
<script type="module">
  import { SearchClient } from "./js/index.js";

  const response = await fetch("./feria-2026.tar.gz");
  const client = await SearchClient.fromBundle(response);

  const result = client.search("robtóica");              // fuzzy default
  console.log(result.hits);

  const prefix = client.search("pabell", { mode: "prefix" });
  const exact = client.search("robótica", { mode: "exact" });
</script>
```

`fromBundle` accepts:

- a `Response` from `fetch`;
- a `Blob` or `File`;
- an `ArrayBuffer`;
- a `Uint8Array`;
- a `ReadableStream`.

The bundle is decompressed with the browser's native gzip stream and parsed
with a small TAR reader. It is never extracted to disk.

## API

```js
const client = await SearchClient.fromBundle(input, {
  policy: {
    maxEdits: 2,
    minSimilarity: 0.75,
    maxPrefixTerms: 6,
    maxFuzzyTerms: 3,
    phraseBoost: 1.5,
  },
});

client.manifest;
client.stats;       // documents, fields, forms, units, terms
client.search(query, {
  mode: "fuzzy",    // fuzzy | prefix | exact
  language: "es",
  limit: 10,
  offset: 0,
  view: "lang-es",
  statuses: ["proposed", "approved"],
  fieldPaths: ["title"],
  formTypes: ["term", "query"],
  expand: true,
  minScore: 0,
  fieldBoosts: { title: 2.0 },
  facets: ["language", "field_path", "form_type", "status"],
  minShouldMatch: 1,
  stopwords: ["de"],
  synonyms: { robots: ["drones"] },
  phraseSlop: 1,
});
```

The result includes:

```js
{
  query,
  mode,
  total,
  offset,
  limit,
  hits: [{
    documentId,
    language,
    score,
    matchedTerms,
    fields: [{
      fieldId,
      path,
      language,
      text,
      score,
      matchedTerms,
      matchedForms,
      reasons,
      snippet,
      highlights: [{ term, start, end }],
    }],
  }],
  queryTerms,
  facets,
  nextOffset,
  previousOffset,
  index,
  tookMs,
}
```

Fuzzy is the default. Exact search must be requested with `mode: "exact"`;
partial-word completion is available with `mode: "prefix"`.

## Filters and views

The client supports language, review status, field path, form type, and artifact
view filters. Views can restrict languages, paths, form types, statuses, and
concept-expansion depth.

## Tests

The test suite is a browser page, not a Node program:

```bash
python3 -m http.server 8765
```

Open:

```text
http://127.0.0.1:8765/js/test/index.html
```

The page loads `js/test/fixtures/search-demo.tar.gz`, runs the assertions, and
shows `PASS` or `FAIL`.

## Limitations

- The whole artifact is parsed in browser memory; this is intended for small
  and medium bundles.
- There is no precomputed index, Web Worker, IndexedDB, or offline cache.
- There is no compiler, generation, Artifact API, or model call in JavaScript.
- `DecompressionStream("gzip")` is required.
