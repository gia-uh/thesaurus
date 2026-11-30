# Search fixtures

- `search-demo.tar.gz`: full artifact generated from `tests/search_fixture.py`.
- `empty-layers.tar.gz`: field-only artifact with no forms, concepts, relations,
  or links. It exercises search and JSONL loading when generation layers are
  disabled.

`search-demo.tar.gz` regenerates with:

```bash
uv run python - <<'PY'
import tempfile
from pathlib import Path
from tests.search_fixture import build_search_artifact
from thesaurus.artifact.bundle import export_bundle

tmp = Path(tempfile.mkdtemp())
export_bundle(build_search_artifact(tmp), Path("js/test/fixtures/search-demo.tar.gz"), overwrite=True)
PY
```

`empty-layers.tar.gz` is generated from an artifact written with
`forms=[]`, `concepts=[]`, `relations=[]`, and `links=[]`.
