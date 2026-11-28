"""Shared enumerations for configuration and artifact models."""

from enum import StrEnum


class FormType(StrEnum):
    """Kind of generated retrieval form."""

    PARAPHRASE = "paraphrase"
    QUERY = "query"
    TERM = "term"
    ANSWER = "answer"


class Status(StrEnum):
    """Review status of a derived artifact record."""

    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"


class RelationType(StrEnum):
    """Semantic relation between two concepts."""

    EQUIVALENT = "equivalent"
    PARAPHRASE = "paraphrase"
    ABBREVIATION = "abbreviation"
    BROADER = "broader"
    NARROWER = "narrower"
    RELATED = "related"


class InputFormat(StrEnum):
    """Supported input formats."""

    AUTO = "auto"
    JSON = "json"
    JSONL = "jsonl"
    CSV = "csv"


class ArrayMode(StrEnum):
    """How to treat arrays of strings found in JSON input."""

    INDEX = "index"
    JOIN = "join"
    FIRST = "first"


class ContextMode(StrEnum):
    """How much surrounding document context the generator receives."""

    FIELD = "field"
    DOCUMENT = "document"
    AUTO = "auto"


class ThresholdMode(StrEnum):
    """How the minimum semantic similarity is computed."""

    RELATIVE = "relative"
    ABSOLUTE = "absolute"
    ADAPTIVE = "adaptive"


class TranslationStrategy(StrEnum):
    """When target-language text is produced."""

    TRANSLATE_SOURCE = "translate_source"
    TRANSLATE_CANDIDATES = "translate_candidates"
    SELECT_THEN_TRANSLATE = "select_then_translate"


class BuildStatus(StrEnum):
    """Lifecycle of a build job."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class LinkSourceType(StrEnum):
    """Kind of record a concept link originates from."""

    FIELD = "field"
    FORM = "form"
