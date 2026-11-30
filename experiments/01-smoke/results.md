# Smoke experiment — results

Date: 2026-11-30
Commit: `10e3ce8`
Models: `nvidia-nemotron-3.5-bolt-e4b-4gb` (LLM),
`text-embedding-nomic-embed-text-v1.5-embedding` (768-d embeddings), LM Studio at
`http://127.0.0.1:1234/v1`.

## Setup

- 8 synthetic Spanish documents.
- 2 fields per document: `title` and `description`.
- 16 fields, translated to English (`translate_source`).
- `context.mode: auto`, `max_tokens: 2048`.
- Forms requested: 2 paraphrases, 2 queries, 3 terms, 1 answer per field and
  language.
- Candidate multiplier: 2.
- Build concurrency: 1, one build at a time.
- Cache enabled.

## Canary

2 documents, 1 field, 1 target language:

- Build: 67.3 s, no warnings.
- Artifact: valid, 12 forms, 10 concepts, 10 relations.
- Cached rebuild: 22 hits, 0 misses, 7 ms.
- Search `robtóica` → `canary-1` in fuzzy mode.

## Main build

- Build time: 838.5 s (~14 min).
- Documents: 8.
- Fields: 16.
- Forms: 153.
- Concepts: 79.
- Relations: 98.
- Links: 123.
- Warnings: none.
- Artifact validation: valid.
- Bundle: 17,981 bytes (~18 KB).
- Cached rebuild: 286 hits, 0 misses, 134 ms.

Cache misses on the first build include one entry per translation, generation,
and embedded candidate text; the 283 misses are not 283 model calls. The actual
LLM calls are 16 translations + 32 generations = 48.

## Query evaluation

13 curated queries, evaluated with the Python runtime:

- Top-1: 13/13.
- Top-5: 13/13.
- MRR: 1.0000.
- Average search latency: 0.203 ms.
- p95 search latency: 0.322 ms.

| Case | Mode | Top result |
|---|---|---|
| exact-robotica | exact | doc-1 |
| exact-paneles | exact | doc-2 |
| exact-salud | exact | doc-6 |
| exact-agricultura | exact | doc-8 |
| typo-robotica | fuzzy | doc-1 |
| typo-drones | fuzzy | doc-1 |
| typo-energia | fuzzy | doc-2 |
| semantic-robots | fuzzy | doc-1 |
| semantic-productos | fuzzy | doc-5 |
| semantic-musica | fuzzy | doc-7 |
| phrase-ia | exact | doc-3 |
| english-robotics | fuzzy/en | doc-1 |
| english-solar | fuzzy/en | doc-2 |

The dataset is curated and small. This result proves the mechanics, not general
retrieval quality.

### Typo comparison

- `robtóica`: fuzzy finds `doc-1`; exact returns nothing.
- `drons`: fuzzy finds `doc-1`; exact returns nothing.
- `enerjia solar`: fuzzy finds `doc-2`; exact also finds `doc-2` because
  `solar` is an exact token. It is not a clean typo-only comparison.

## Additional probes

| Query | Results | Observation |
|---|---|---|
| `drones` | doc-1 | correct |
| `energía` | doc-2 | correct |
| `arte` | doc-4 | correct |
| `comida` | doc-5 | correct |
| `salud` | doc-6, doc-8 | correct first; extra expansion noise |
| `música` | doc-7 | correct |
| `huertos` | doc-8 | correct |
| `pabelllon` | doc-1 | typo handled |
| `agrikultura` | doc-8, doc-5 | both agriculture-related |
| `muscia` | doc-7 | typo handled |
| `taller` | doc-3, doc-8 | both workshops |
| `comunidad` | doc-6, doc-2, doc-8 | all community-related |
| `cultura` | none | field coverage gap: no category field |
| `robots industriales` | doc-1 | correct |
| `artificial intelligence` (en) | doc-3, doc-8 | correct first; extra expansion noise |
| `community health` (en) | doc-6, doc-8, doc-2 | correct first; extra expansion noise |
| `solar energy` (en) | doc-2 | correct |
| `xyz inexistente` | none | no false positives |

## Browser smoke test

The same bundle was loaded by the vanilla JS client in headless Chrome:

- Bundle: 8 docs, 16 fields, 153 forms.
- `robtóica` → doc-1.
- `paneles solares` (exact) → doc-2.
- `robotics` (en) → doc-1.
- 3/3 passed.

## Findings

1. The full pipeline works end-to-end with the two local LM Studio models.
2. Translation and generation are usable despite the small 4B model.
3. The translator sometimes echoed source text as the item key. This was fixed
   with content-based and order-based key recovery.
4. Incremental cache is effective: the rebuild is 134 ms with zero model calls.
5. The concept graph is noisy: 79 concepts and 98 relations for 16 fields, with
   93 of 98 relations being `related`. Co-occurrence and model-declared generic
   concepts inflate the graph.
6. Concept expansion causes some secondary false positives (`salud` also returns
   doc-8; `community health` also returns doc-8 and doc-2).
7. Field coverage matters: `cultura` finds nothing because the corpus has no
   `category` field and the descriptions do not contain the word.
8. The 14-minute build is acceptable for a smoke test but too slow for a larger
   corpus at concurrency 1. The local model, not the compiler, is the bottleneck.
9. The 18 KB bundle is small and the browser path works without Node or a
   search server.

## Next steps

1. Add a `category` field and rerun with 3 fields.
2. Constrain concepts to 2–3 domain-specific terms and prefer explicit relation
   types over co-occurrence.
3. Add negative queries and precision@3 to the evaluation.
4. Measure with concurrency 2 to see whether the local model handles it safely.
5. Compare one larger local model against the 4B model before scaling the corpus.
