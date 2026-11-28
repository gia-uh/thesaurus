"""Adapter selection by configured or inferred format."""

from thesaurus.adapters.base import InputAdapter
from thesaurus.adapters.csv import CsvAdapter
from thesaurus.adapters.json import JsonAdapter
from thesaurus.config import CompilerConfig
from thesaurus.types import InputFormat


class AdapterRegistry:
    """Resolve the adapter for a configuration."""

    def __init__(self) -> None:
        self._adapters: dict[InputFormat, InputAdapter] = {
            InputFormat.JSON: JsonAdapter(),
            InputFormat.JSONL: JsonAdapter(),
            InputFormat.CSV: CsvAdapter(),
        }

    def get(self, config: CompilerConfig) -> InputAdapter:
        if config.input.path is None:
            raise ValueError("input.path is required when records are not provided")
        fmt = config.input.format
        if fmt == InputFormat.AUTO:
            suffix = config.input.path.suffix.lower().lstrip(".")
            try:
                fmt = InputFormat(suffix)
            except ValueError:
                fmt = InputFormat.JSON
            if fmt == InputFormat.AUTO:
                fmt = InputFormat.JSON
        return self._adapters[fmt]
