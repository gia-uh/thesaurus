"""Input adapter contract."""

from collections.abc import Iterator
from typing import Protocol

from thesaurus.config import CompilerConfig
from thesaurus.models import Record


class InputAdapter(Protocol):
    """Turn an input source into canonical records."""

    name: str

    def read(self, config: CompilerConfig) -> Iterator[Record]:
        """Yield one canonical record per input document."""
        ...
