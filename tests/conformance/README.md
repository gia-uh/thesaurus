# Conformance fixture

`artifact.tar.gz` is generated from `tests/search_fixture.py`. `cases.json` is
shared by the Python and browser test suites.

The fixture covers exact, prefix, fuzzy, phrase, filters, views, review
statuses, pagination, concept expansion, and negative queries.

Regenerate the artifact with:

```bash
uv run python - <<'PY'
import tempfile
from pathlib import Path
from tests.search_fixture import build_search_artifact
from thesaurus.artifact.bundle import export_bundle

tmp = Path(tempfile.mkdtemp())
export_bundle(
    build_search_artifact(tmp),
    Path("tests/conformance/artifact.tar.gz"),
    overwrite=True,
)
PY
```

After changing the fixture, run both suites:

```bash
uv run pytest tests/test_conformance.py -q
python3 -m http.server 8765
# open http://127.0.0.1:8765/js/test/index.html
```
