# Hard query evaluation

A small, deliberately difficult query set over the smoke-test artifact:

- queries with no expected result;
- ambiguous queries;
- one field-coverage gap (`cultura`);
- typos;
- English queries.

It does not rebuild the artifact; it measures the existing one.

```bash
cd experiments/02-hard
uv run --project ../.. python evaluate.py
```

`results.json` is written next to the script. The set is intentionally small and
is not a substitute for a human-labeled corpus with distractors.
