"""Offline compiler for multilingual lexical search artifacts."""

from thesaurus.artifact.reader import Artifact
from thesaurus.compiler import Compiler, compile_records
from thesaurus.config import CompilerConfig, load_config

__version__ = "0.2.0"

__all__ = [
    "Artifact",
    "Compiler",
    "CompilerConfig",
    "__version__",
    "compile_records",
    "load_config",
]
