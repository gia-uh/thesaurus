# Configuration

The configuration describes how to build an artifact. Concepts, relations, and
views are artifact data, not configuration.

The complete example is [`config.example.yaml`](../config.example.yaml). A local
LM Studio variant is [`config.lmstudio.yaml`](../config.lmstudio.yaml).

## Top-level

```yaml
version: 1
input: {...}
languages: {...}
models: {...}
context: {...}
forms: {...}
generation: {...}
selection: {...}
translation: {...}
output: {...}
cache: {...}
seed: 42
```

## input

| Key | Default | Meaning |
|---|---|---|
| `path` | — | Corpus path; required when records are not passed in code |
| `format` | `auto` | `auto`, `json`, `jsonl`, `csv` |
| `encoding` | `utf-8` | Input encoding |
| `id_path` | `id` | Dotted path to the document ID |
| `language_path` | `language` | Dotted path to the source language |
| `translations_path` | `translations` | Dotted path to provided translations |
| `metadata_paths` | `[]` | Paths stored as metadata, not fields |
| `field_paths` | `[]` | Restrict ingestion to these paths |
| `exclude_paths` | `[]` | Drop these subtrees |
| `array_mode` | `index` | `index`, `join`, `first` |
| `keep_source` | `false` | Keep the original record in the artifact |
| `csv.delimiter` | `,` | CSV delimiter |
| `csv.translation_suffix` | `__{lang}` | CSV translation columns, e.g. `title__en` |

Nested JSON is flattened into dotted paths. Arrays become indexed paths such as
`tags[0]` unless `array_mode` says otherwise. Non-string leaves become metadata.

## languages

```yaml
languages:
  source: es
  targets: [en]
```

The source language cannot be a target. Every non-source target is translated
and searched independently.

## models

```yaml
models:
  llm: gpt-4.1-mini
  embedding: text-embedding-3-small
  base_url: null
  api_key_env: API_KEY
  embedding_batch_tokens: 8000
```

Any OpenAI-compatible endpoint works. `base_url` is optional. The API key is read
from the environment variable named by `api_key_env`.

## context

```yaml
context:
  mode: auto
  max_tokens: 4096
  include_field_id: true
```

- `field`: field text only.
- `document`: full document, truncated to the token budget.
- `auto`: full document if it fits; otherwise an extractive summary, relevant
  siblings, metadata, and the field-id hint.

Context assembly is deterministic and makes no extra model calls.

## forms

```yaml
forms:
  paraphrases: 3
  queries: 3
  terms: 5
  answer: 1
```

Maximum selected forms per field and language. Zero disables the type both in
the model response schema and in selection, so no tokens are spent asking for
it.

## generation

```yaml
generation:
  candidate_multiplier: 3
  temperature: 0.7
  max_concurrency: 4
  retries: 2
  max_field_chars: 8000
  max_form_chars: 500
  concepts: true
  relations: true
  max_concepts: 3
  max_relations: 3
  cooccurrence: false
```

`candidate_multiplier` asks the model for more candidates than the final target.
`max_concurrency` controls parallel model calls. Lower it for local models.

`concepts` and `relations` control the graph layer. Disabling them removes those
fields from the LLM response schema and skips graph construction. `relations`
requires `concepts`. If every form count is zero and both graph flags are false,
the compiler skips generation entirely.

`max_concepts` and `max_relations` cap the model output and are applied again
deterministically before graph construction. `cooccurrence` is off by default:
weak `related` edges from terms appearing in the same field are only added when
explicitly enabled.

## selection

```yaml
selection:
  strategy: pareto
  diversity: between_candidates
  thresholds:
    paraphrases:
      mode: relative
      percentile: 0.5
      absolute: 0.85
      floor: 0.60
      step: 0.05
    queries:
      mode: relative
      percentile: 0.5
      absolute: 0.75
      floor: 0.55
      step: 0.05
    terms: null
    answer: null
```

Threshold modes:

- `relative`: percentile of the candidate similarity distribution.
- `absolute`: fixed cosine cutoff.
- `adaptive`: starts at `absolute` and descends by `step` toward `floor`.

`terms` and `answer` use relevance ranking when their threshold is `null`.
Selection keeps a Pareto front and picks a relevant, diverse subset.

## translation

```yaml
translation:
  strategy: translate_source
  glossary: null
  preserve: []
```

Strategies:

- `translate_source` (default): translate fields, generate per language.
- `translate_candidates`: generate in the source language, translate candidates.
- `select_then_translate`: select in the source language, translate selected forms.

A glossary is a YAML mapping:

```yaml
robótica:
  en: robotics
```

`preserve` lists terms the model must not translate.

## output

```yaml
output:
  path: artifact
  artifact_id: null
  layout: layered
  compression: none
  overwrite: false
```

`artifact_id` defaults to a slug of the output directory name. A non-empty target
is refused unless `overwrite` is true.

## cache

```yaml
cache:
  enabled: true
  path: null
```

The cache is content-addressed and lives next to the artifact by default:
`{artifact_parent}/.thesaurus-cache`. It caches translations, generation, and
embeddings. A fully cached rebuild makes no model calls and needs no credentials.

CLI overrides:

```bash
thesaurus build --config config.yaml --cache-dir ./cache
thesaurus build --config config.yaml --no-cache
```

## seed

`seed` is reserved for deterministic sampling. It is recorded in the manifest and
part of the semantic config hash.
