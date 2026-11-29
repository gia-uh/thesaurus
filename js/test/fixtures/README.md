# Search fixture

`search-demo.tar.gz` is generated from the Python test fixture in
`tests/search_fixture.py` and exported with `thesaurus.artifact.export_bundle`.

Regenerate it with:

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
