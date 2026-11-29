"""In-memory inverted index over an artifact."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from thesaurus.artifact import Artifact
from thesaurus.models import View
from thesaurus.normalize import normalize
from thesaurus.types import FormType, RelationType, Status
from thesaurus_search.fuzzy import trigrams
from thesaurus_search.models import IndexStats
from thesaurus_search.text import normalize_text, tokenize

FIELD_WEIGHT = 1.0
TRANSLATION_WEIGHT = 0.95
FORM_WEIGHTS = {
    FormType.QUERY: 0.9,
    FormType.TERM: 0.85,
    FormType.PARAPHRASE: 0.75,
    FormType.ANSWER: 0.6,
}
RELATION_WEIGHTS = {
    RelationType.EQUIVALENT: 0.7,
    RelationType.ABBREVIATION: 0.7,
    RelationType.PARAPHRASE: 0.6,
    RelationType.NARROWER: 0.4,
    RelationType.BROADER: 0.35,
    RelationType.RELATED: 0.25,
}


@dataclass(slots=True)
class Unit:
    """One tokenized searchable unit: a field text or a generated form."""

    id: str
    kind: str
    document_id: str
    field_id: str
    path: str
    language: str
    text: str
    normalized_text: str
    tokens: list[str]
    weight: float
    form_id: str | None = None
    form_type: FormType | None = None
    status: Status | None = None


@dataclass(slots=True)
class ExpansionTerm:
    """A term reached through the concept graph."""

    term: str
    weight: float
    concept_id: str
    source: str


class SearchIndex:
    """A read-only inverted index built from an artifact."""

    def __init__(self, artifact: Artifact) -> None:
        self.artifact = artifact
        self.units: dict[str, Unit] = {}
        self.postings: dict[str, dict[str, int]] = defaultdict(dict)
        self.vocabulary: list[str] = []
        self.term_df: dict[str, int] = {}
        self.trigram_index: dict[str, list[str]] = defaultdict(list)
        self.avg_length = 1.0
        self.fields = {field.id: field for field in artifact.fields.all()}
        self.documents = {document.id: document for document in artifact.documents.all()}
        self.views = {view.id: view for view in artifact.views.all()}
        self.concept_tokens: dict[str, set[str]] = {}
        self.label_tokens: dict[str, set[str]] = defaultdict(set)
        self.concept_relations: dict[
            str, list[tuple[str, RelationType, float]]
        ] = defaultdict(list)
        self._build()

    @classmethod
    def open(cls, path: str | Path) -> SearchIndex:
        """Open an artifact directory and build its index."""
        return cls(Artifact.open(path))

    @property
    def stats(self) -> IndexStats:
        forms = sum(1 for unit in self.units.values() if unit.kind == "form")
        return IndexStats(
            documents=len(self.documents),
            fields=len(self.fields),
            forms=forms,
            units=len(self.units),
            terms=len(self.vocabulary),
        )

    def view(self, name: str) -> View:
        try:
            return self.views[name]
        except KeyError as exc:
            raise KeyError(f"unknown view: {name}") from exc

    def expansion_terms(
        self, query_tokens: list[str], depth: int = 1, limit: int = 12
    ) -> list[ExpansionTerm]:
        """Expand query tokens through concept labels and relations."""
        if depth <= 0 or not self.concept_relations:
            return []
        seeds: set[str] = set()
        for token in query_tokens:
            seeds.update(self.label_tokens.get(token, ()))
        if not seeds:
            return []

        skipped = set(query_tokens)
        expansions: dict[tuple[str, str], ExpansionTerm] = {}
        frontier = set(seeds)
        visited = set(seeds)
        for level in range(1, depth + 1):
            next_frontier: set[str] = set()
            level_factor = 0.8 ** (level - 1)
            for concept_id in sorted(frontier):
                for target_id, relation_type, relation_weight in self.concept_relations.get(
                    concept_id, ()
                ):
                    for term in sorted(self.concept_tokens.get(target_id, ())):
                        if term in skipped or term not in self.postings:
                            continue
                        weight = (
                            RELATION_WEIGHTS.get(relation_type, 0.2)
                            * min(1.0, relation_weight)
                            * level_factor
                        )
                        if weight <= 0:
                            continue
                        key = (term, target_id)
                        existing = expansions.get(key)
                        if existing is None or weight > existing.weight:
                            expansions[key] = ExpansionTerm(
                                term=term,
                                weight=weight,
                                concept_id=target_id,
                                source=concept_id,
                            )
                    next_frontier.add(target_id)
            frontier = next_frontier - visited
            visited.update(next_frontier)
            if not frontier:
                break

        ranked = sorted(
            expansions.values(),
            key=lambda item: (-item.weight, item.term, item.concept_id),
        )
        return ranked[:limit]

    def _build(self) -> None:
        for field in self.fields.values():
            self._add_unit(
                Unit(
                    id=f"field:{field.id}",
                    kind="field",
                    document_id=field.document_id,
                    field_id=field.id,
                    path=field.path,
                    language=field.language,
                    text=field.text,
                    normalized_text=normalize_text(field.text),
                    tokens=tokenize(field.text),
                    weight=FIELD_WEIGHT,
                )
            )
            for language, translation in field.translations.items():
                if not translation.text.strip():
                    continue
                self._add_unit(
                    Unit(
                        id=f"translation:{field.id}:{language}",
                        kind="translation",
                        document_id=field.document_id,
                        field_id=field.id,
                        path=field.path,
                        language=language,
                        text=translation.text,
                        normalized_text=normalize_text(translation.text),
                        tokens=tokenize(translation.text),
                        weight=TRANSLATION_WEIGHT,
                        status=translation.status,
                    )
                )

        for form in self.artifact.forms.all():
            field = self.fields.get(form.field_id)
            if field is None:
                continue
            self._add_unit(
                Unit(
                    id=f"form:{form.id}",
                    kind="form",
                    document_id=form.document_id,
                    field_id=field.id,
                    path=field.path,
                    language=form.language,
                    text=form.text,
                    normalized_text=normalize_text(form.text),
                    tokens=tokenize(form.text),
                    weight=FORM_WEIGHTS.get(form.type, 0.6),
                    form_id=form.id,
                    form_type=form.type,
                    status=form.status,
                )
            )

        self.vocabulary = sorted(self.postings)
        self.term_df = {term: len(units) for term, units in self.postings.items()}
        if self.units:
            self.avg_length = sum(len(unit.tokens) for unit in self.units.values()) / len(
                self.units
            )
        for term in self.vocabulary:
            if len(term) < 4:
                continue
            for trigram in trigrams(term):
                self.trigram_index[trigram].append(term)
        self._build_concepts()

    def _add_unit(self, unit: Unit) -> None:
        if not unit.tokens:
            return
        self.units[unit.id] = unit
        for term, frequency in Counter(unit.tokens).items():
            self.postings[term][unit.id] = frequency

    def _build_concepts(self) -> None:
        for concept in self.artifact.concepts.all():
            if concept.status == Status.REJECTED:
                continue
            tokens: set[str] = set()
            for labels in concept.labels.values():
                for label in labels:
                    normalized = normalize(label)
                    if not normalized:
                        continue
                    for token in tokenize(normalized):
                        if len(token) > 2:
                            tokens.add(token)
                            self.label_tokens[token].add(concept.id)
            self.concept_tokens[concept.id] = tokens

        for relation in self.artifact.relations.all():
            if relation.status == Status.REJECTED:
                continue
            self.concept_relations[relation.source_id].append(
                (relation.target_id, relation.type, relation.weight)
            )
            self.concept_relations[relation.target_id].append(
                (relation.source_id, relation.type, relation.weight)
            )
