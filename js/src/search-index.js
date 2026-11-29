import { trigrams } from "./fuzzy.js";
import { normalize, normalizeText, tokenize } from "./text.js";

const FIELD_WEIGHT = 1.0;
const TRANSLATION_WEIGHT = 0.95;
const FORM_WEIGHTS = {
  query: 0.9,
  term: 0.85,
  paraphrase: 0.75,
  answer: 0.6,
};
const RELATION_WEIGHTS = {
  equivalent: 0.7,
  abbreviation: 0.7,
  paraphrase: 0.6,
  narrower: 0.4,
  broader: 0.35,
  related: 0.25,
};

export class SearchIndex {
  constructor(bundle) {
    this.bundle = bundle;
    this.manifest = bundle.manifest;
    this.units = new Map();
    this.postings = new Map();
    this.termDf = new Map();
    this.vocabulary = [];
    this.trigramIndex = new Map();
    this.avgLength = 1;
    this.documents = new Map(bundle.documents.map((document) => [document.id, document]));
    this.fields = new Map(bundle.fields.map((field) => [field.id, field]));
    this.views = new Map(bundle.views.map((view) => [view.id, view]));
    this.conceptTokens = new Map();
    this.labelTokens = new Map();
    this.conceptRelations = new Map();
    this._build();
  }

  get stats() {
    let forms = 0;
    for (const unit of this.units.values()) {
      if (unit.kind === "form") forms += 1;
    }
    return {
      documents: this.documents.size,
      fields: this.fields.size,
      forms,
      units: this.units.size,
      terms: this.vocabulary.length,
    };
  }

  view(name) {
    const view = this.views.get(name);
    if (!view) throw new Error(`unknown view: ${name}`);
    return view;
  }

  expansionTerms(queryTokens, depth = 1, limit = 12) {
    if (depth <= 0 || !this.conceptRelations.size) return [];
    const seeds = new Set();
    for (const token of queryTokens) {
      for (const conceptId of this.labelTokens.get(token) ?? []) {
        seeds.add(conceptId);
      }
    }
    if (!seeds.size) return [];

    const skipped = new Set(queryTokens);
    const expansions = new Map();
    let frontier = new Set(seeds);
    const visited = new Set(seeds);

    for (let level = 1; level <= depth; level += 1) {
      const nextFrontier = new Set();
      const levelFactor = 0.8 ** (level - 1);
      for (const conceptId of [...frontier].sort()) {
        for (const relation of this.conceptRelations.get(conceptId) ?? []) {
          for (const term of [...(this.conceptTokens.get(relation.targetId) ?? [])].sort()) {
            if (skipped.has(term) || !this.postings.has(term)) continue;
            const weight =
              (RELATION_WEIGHTS[relation.type] ?? 0.2) *
              Math.min(1, relation.weight) *
              levelFactor;
            if (weight <= 0) continue;
            const key = `${term}\u0000${relation.targetId}`;
            const existing = expansions.get(key);
            if (!existing || weight > existing.weight) {
              expansions.set(key, {
                term,
                weight,
                conceptId: relation.targetId,
                source: conceptId,
              });
            }
          }
          nextFrontier.add(relation.targetId);
        }
      }
      frontier = new Set([...nextFrontier].filter((id) => !visited.has(id)));
      for (const id of nextFrontier) visited.add(id);
      if (!frontier.size) break;
    }

    return [...expansions.values()]
      .sort((left, right) => {
        if (left.weight !== right.weight) return right.weight - left.weight;
        if (left.term !== right.term) return left.term.localeCompare(right.term);
        return left.conceptId.localeCompare(right.conceptId);
      })
      .slice(0, limit);
  }

  _build() {
    for (const field of this.bundle.fields) {
      this._addUnit({
        id: `field:${field.id}`,
        kind: "field",
        documentId: field.document_id,
        fieldId: field.id,
        path: field.path,
        language: field.language,
        text: field.text,
        normalizedText: normalizeText(field.text),
        tokens: tokenize(field.text),
        weight: FIELD_WEIGHT,
        formId: null,
        formType: null,
        status: null,
      });
      for (const [language, translation] of Object.entries(field.translations ?? {})) {
        if (!translation || !translation.text || !translation.text.trim()) continue;
        this._addUnit({
          id: `translation:${field.id}:${language}`,
          kind: "translation",
          documentId: field.document_id,
          fieldId: field.id,
          path: field.path,
          language,
          text: translation.text,
          normalizedText: normalizeText(translation.text),
          tokens: tokenize(translation.text),
          weight: TRANSLATION_WEIGHT,
          formId: null,
          formType: null,
          status: translation.status ?? "proposed",
        });
      }
    }

    for (const form of this.bundle.forms) {
      const field = this.fields.get(form.field_id);
      if (!field) continue;
      this._addUnit({
        id: `form:${form.id}`,
        kind: "form",
        documentId: form.document_id,
        fieldId: field.id,
        path: field.path,
        language: form.language,
        text: form.text,
        normalizedText: normalizeText(form.text),
        tokens: tokenize(form.text),
        weight: FORM_WEIGHTS[form.type] ?? 0.6,
        formId: form.id,
        formType: form.type,
        status: form.status ?? "proposed",
      });
    }

    this.vocabulary = [...this.postings.keys()].sort();
    for (const term of this.vocabulary) {
      this.termDf.set(term, this.postings.get(term).size);
    }
    if (this.units.size) {
      let total = 0;
      for (const unit of this.units.values()) total += unit.tokens.length;
      this.avgLength = total / this.units.size;
    }
    for (const term of this.vocabulary) {
      if (term.length < 4) continue;
      for (const trigram of trigrams(term)) {
        if (!this.trigramIndex.has(trigram)) this.trigramIndex.set(trigram, []);
        this.trigramIndex.get(trigram).push(term);
      }
    }
    this._buildConcepts();
  }

  _addUnit(unit) {
    if (!unit.tokens.length) return;
    this.units.set(unit.id, unit);
    const frequencies = new Map();
    for (const token of unit.tokens) {
      frequencies.set(token, (frequencies.get(token) ?? 0) + 1);
    }
    for (const [term, frequency] of frequencies) {
      if (!this.postings.has(term)) this.postings.set(term, new Map());
      this.postings.get(term).set(unit.id, frequency);
    }
  }

  _buildConcepts() {
    for (const concept of this.bundle.concepts) {
      if (concept.status === "rejected") continue;
      const tokens = new Set();
      for (const labels of Object.values(concept.labels ?? {})) {
        for (const label of labels) {
          const normalized = normalize(label);
          if (!normalized) continue;
          for (const token of tokenize(normalized)) {
            if (token.length > 2) {
              tokens.add(token);
              if (!this.labelTokens.has(token)) this.labelTokens.set(token, new Set());
              this.labelTokens.get(token).add(concept.id);
            }
          }
        }
      }
      this.conceptTokens.set(concept.id, tokens);
    }

    for (const relation of this.bundle.relations) {
      if (relation.status === "rejected") continue;
      const entry = {
        targetId: relation.target_id,
        type: relation.type,
        weight: relation.weight ?? 1,
      };
      if (!this.conceptRelations.has(relation.source_id)) {
        this.conceptRelations.set(relation.source_id, []);
      }
      if (!this.conceptRelations.has(relation.target_id)) {
        this.conceptRelations.set(relation.target_id, []);
      }
      this.conceptRelations.get(relation.source_id).push(entry);
      this.conceptRelations.get(relation.target_id).push({
        targetId: relation.source_id,
        type: relation.type,
        weight: relation.weight ?? 1,
      });
    }
  }
}
