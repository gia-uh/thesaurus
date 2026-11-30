# Evaluation and conformance

Two different checks exist.

## Conformance: Python vs JavaScript

`tests/conformance/` contains a shared artifact bundle and query cases:

```text
tests/conformance/
  artifact.tar.gz
  cases.json
```

The same files are consumed by:

- `tests/test_conformance.py`;
- the browser suite in `js/test/test.js`.

The cases cover exact, prefix, fuzzy, phrase, language filters, views,
rejections, pagination, expansion, and negative queries. This prevents the
Python and browser runtimes from drifting apart.

Run:

```bash
uv run pytest tests/test_conformance.py -q
python3 -m http.server 8765
# open http://127.0.0.1:8765/js/test/index.html
```

## Hard query set

`experiments/02-hard/` evaluates the existing smoke-test artifact with:

- negative queries;
- ambiguous queries;
- a field-coverage gap (`cultura`);
- typos;
- English queries.

```bash
cd experiments/02-hard
uv run --project ../.. python evaluate.py
```

Latest result on the 8-document smoke artifact:

```text
13 queries | precision@1 0.846 | precision@3 0.808 | recall@5 1.000
           | MRR 0.894 | negative false-positive rate 0.000
```

The extra result for `salud` lowered precision@3: concept expansion returned
`doc-8` in addition to the relevant `doc-6`. This is why graph quality is the
next iteration.

The set is small and manually curated. It is a regression signal, not a
benchmark.

## What to expand next

- more documents with near-duplicate distractors;
- queries written without looking at the corpus;
- human-labeled relevance;
- comparison between local models;
- graph-on vs graph-off comparison.
