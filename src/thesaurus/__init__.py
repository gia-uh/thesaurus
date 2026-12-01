"""Offline compiler for multilingual lexical search artifacts."""

from thesaurus.artifact import (
    Artifact,
    ValidationIssue,
    ValidationReport,
    validate_artifact,
)
from thesaurus.compiler import Compiler, compile_records
from thesaurus.config import CompilerConfig, load_config

__version__ = "0.3.0"

__all__ = [
    "Artifact",
    "Compiler",
    "CompilerConfig",
    "ValidationIssue",
    "ValidationReport",
    "__version__",
    "compile_records",
    "load_config",
    "validate_artifact",
]
