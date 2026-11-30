"""Concept, relation, and link building."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from thesaurus.ids import stable_id
from thesaurus.models import Concept, Form, Link, Provenance, Relation
from thesaurus.normalize import normalize
from thesaurus.types import FormType, LinkSourceType, RelationType, Status


@dataclass(slots=True)
class ConceptMention:
    """One concept observed in a field."""

    language: str
    field_id: str
    label: str
    definition: str | None = None


@dataclass(slots=True)
class RelationMention:
    """One relation observed in a field."""

    language: str
    field_id: str
    source: str
    target: str
    type: RelationType = RelationType.RELATED


@dataclass(slots=True)
class Graph:
    """Derived graph layer."""

    concepts: list[Concept] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)


def build_graph(
    mentions: list[ConceptMention],
    relation_mentions: list[RelationMention],
    *,
    model: str,
    config_hash: str,
    include_relations: bool = True,
    include_cooccurrence: bool = False,
) -> Graph:
    """Merge mentions into deduplicated concepts, relations, and links."""
    provenance = Provenance(method="llm", model=model, config_hash=config_hash)
    concepts: dict[str, Concept] = {}
    links: dict[str, Link] = {}

    for mention in mentions:
        key = normalize(mention.label)
        if not key:
            continue
        concept_id = stable_id("concept", mention.language, key)
        concept = concepts.get(concept_id)
        if concept is None:
            concept = Concept(
                id=concept_id,
                labels={mention.language: [mention.label.strip()]},
                definition=mention.definition,
                provenance=provenance,
                status=Status.PROPOSED,
            )
            concepts[concept_id] = concept
        else:
            labels = concept.labels.setdefault(mention.language, [])
            if mention.label.strip().casefold() not in {label.casefold() for label in labels}:
                labels.append(mention.label.strip())
            if concept.definition is None and mention.definition:
                concept.definition = mention.definition

        link_id = stable_id("link", LinkSourceType.FIELD, mention.field_id, concept_id)
        links.setdefault(
            link_id,
            Link(
                id=link_id,
                source_type=LinkSourceType.FIELD,
                source_id=mention.field_id,
                target_id=concept_id,
                weight=1.0,
                provenance=provenance,
                status=Status.PROPOSED,
            ),
        )

    relations: dict[str, Relation] = {}
    for mention in relation_mentions if include_relations else []:
        language = mention.language
        source_id = stable_id("concept", language, normalize(mention.source))
        target_id = stable_id("concept", language, normalize(mention.target))
        if source_id not in concepts or target_id not in concepts or source_id == target_id:
            continue
        _add_relation(
            relations,
            source_id,
            target_id,
            mention.type,
            weight=1.0,
            context=mention.field_id,
            provenance=provenance,
        )

    if not include_relations or not include_cooccurrence:
        return Graph(
            concepts=sorted(concepts.values(), key=lambda item: item.id),
            relations=sorted(relations.values(), key=lambda item: item.id),
            links=sorted(links.values(), key=lambda item: item.id),
        )

    # Co-occurrence creates weak related edges that survive even when the model
    # does not name an explicit relation.
    by_language_field: dict[tuple[str, str], set[str]] = {}
    for mention in mentions:
        key = normalize(mention.label)
        if not key:
            continue
        concept_id = stable_id("concept", mention.language, key)
        by_language_field.setdefault((mention.language, mention.field_id), set()).add(concept_id)

    pair_counts: Counter[tuple[str, str]] = Counter()
    for concept_ids in by_language_field.values():
        ordered = sorted(concept_ids)
        for index, source_id in enumerate(ordered):
            for target_id in ordered[index + 1 :]:
                pair_counts[(source_id, target_id)] += 1
    for (source_id, target_id), count in sorted(pair_counts.items()):
        _add_relation(
            relations,
            source_id,
            target_id,
            RelationType.RELATED,
            weight=float(count),
            context=None,
            provenance=provenance,
        )

    return Graph(
        concepts=sorted(concepts.values(), key=lambda item: item.id),
        relations=sorted(relations.values(), key=lambda item: item.id),
        links=sorted(links.values(), key=lambda item: item.id),
    )


def link_forms(
    forms: list[Form], concepts: list[Concept], *, model: str, config_hash: str
) -> list[Link]:
    """Link term forms that name a concept."""
    by_label: dict[tuple[str, str], str] = {}
    for concept in concepts:
        for language, labels in concept.labels.items():
            for label in labels:
                by_label[(language, normalize(label))] = concept.id

    provenance = Provenance(method="llm", model=model, config_hash=config_hash)
    links: dict[str, Link] = {}
    for form in forms:
        if form.type != FormType.TERM:
            continue
        concept_id = by_label.get((form.language, form.normalized))
        if concept_id is None:
            continue
        link_id = stable_id("link", LinkSourceType.FORM, form.id, concept_id)
        links.setdefault(
            link_id,
            Link(
                id=link_id,
                source_type=LinkSourceType.FORM,
                source_id=form.id,
                target_id=concept_id,
                weight=1.0,
                provenance=provenance,
                status=Status.PROPOSED,
            ),
        )
    return sorted(links.values(), key=lambda item: item.id)


def _add_relation(
    relations: dict[str, Relation],
    source_id: str,
    target_id: str,
    relation_type: RelationType,
    *,
    weight: float,
    context: str | None,
    provenance: Provenance,
) -> None:
    relation_id = stable_id("rel", source_id, target_id, relation_type)
    existing = relations.get(relation_id)
    if existing is not None:
        existing.weight = max(existing.weight, weight)
        if existing.context is None:
            existing.context = context
        return
    relations[relation_id] = Relation(
        id=relation_id,
        source_id=source_id,
        target_id=target_id,
        type=relation_type,
        weight=weight,
        context=context,
        provenance=provenance,
        status=Status.PROPOSED,
    )
