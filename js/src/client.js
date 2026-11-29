import { loadBundle } from "./bundle.js";
import { DEFAULT_POLICY, SearchMode } from "./constants.js";
import { SearchError } from "./errors.js";
import { expandQuery } from "./query.js";
import { SearchIndex } from "./search-index.js";
import { extractPhrases, tokenize, unique } from "./text.js";

const BM25_K1 = 1.2;
const BM25_B = 0.75;

export class SearchClient {
  constructor(bundle, { policy } = {}) {
    this.bundle = bundle;
    this.manifest = bundle.manifest;
    this.index = new SearchIndex(bundle);
    this.policy = { ...DEFAULT_POLICY, ...(policy ?? {}) };
  }

  static async fromBundle(input, options = {}) {
    return new SearchClient(await loadBundle(input), options);
  }

  get stats() {
    return this.index.stats;
  }

  search(query, options = {}) {
    if (typeof query !== "string") throw new SearchError("query must be a string");
    const started = now();
    const mode = normalizeMode(options.mode ?? SearchMode.FUZZY);
    const limit = normalizeNonNegative(options.limit ?? 10, "limit");
    const offset = normalizeNonNegative(options.offset ?? 0, "offset");
    const minScore = options.minScore ?? 0;

    let languages = options.language
      ? new Set(Array.isArray(options.language) ? options.language : [options.language])
      : null;
    let paths = options.fieldPaths ? new Set(options.fieldPaths) : null;
    let formTypes = options.formTypes ? new Set(options.formTypes) : null;
    let statuses = options.statuses === undefined ? null : new Set(options.statuses);
    let depth = this.policy.expansionDepth;

    if (options.view) {
      const view = this.index.view(options.view);
      if (!languages && view.languages) languages = new Set(view.languages);
      if (!paths && view.field_paths) paths = new Set(view.field_paths);
      if (!formTypes && view.form_types) formTypes = new Set(view.form_types);
      if (statuses === null) statuses = new Set(view.statuses);
      depth = view.max_depth ?? this.policy.expansionDepth;
    }
    if (statuses === null) statuses = new Set(["proposed", "approved"]);

    const { remainder, phrases } = extractPhrases(query);
    const tokens = unique([
      ...tokenize(remainder),
      ...phrases.flatMap((phrase) => tokenize(phrase)),
    ]);
    if (!tokens.length) {
      return emptyResponse(query, mode, offset, limit, this.index.stats, started);
    }

    const policy = { ...this.policy, expansionDepth: depth };
    const queryTerms = expandQuery(this.index, tokens, {
      mode,
      expand: options.expand !== false,
      policy,
    });
    if (!queryTerms.length) {
      return emptyResponse(query, mode, offset, limit, this.index.stats, started);
    }

    const unitScores = new Map();
    const unitTerms = new Map();
    const unitPhrases = new Map();
    const totalUnits = Math.max(this.index.units.size, 1);

    for (const queryTerm of queryTerms) {
      const postings = this.index.postings.get(queryTerm.term);
      if (!postings) continue;
      const documentFrequency = this.index.termDf.get(queryTerm.term) ?? 0;
      const inverseFrequency = Math.log(
        1 + (totalUnits - documentFrequency + 0.5) / (documentFrequency + 0.5),
      );
      for (const [unitId, frequency] of postings) {
        const unit = this.index.units.get(unitId);
        if (!allowed(unit, languages, paths, formTypes, statuses)) continue;
        const score =
          inverseFrequency *
          bm25(frequency, unit, this.index.avgLength) *
          queryTerm.weight *
          unit.weight;
        unitScores.set(unitId, (unitScores.get(unitId) ?? 0) + score);
        if (!unitTerms.has(unitId)) unitTerms.set(unitId, []);
        unitTerms.get(unitId).push(queryTerm);
      }
    }

    if (!unitScores.size) {
      return emptyResponse(query, mode, offset, limit, this.index.stats, started);
    }

    for (const unitId of [...unitScores.keys()]) {
      const unit = this.index.units.get(unitId);
      for (const phrase of phrases) {
        if (unit.normalizedText.includes(phrase)) {
          unitScores.set(unitId, unitScores.get(unitId) * this.policy.phraseBoost);
          if (!unitPhrases.has(unitId)) unitPhrases.set(unitId, []);
          unitPhrases.get(unitId).push(phrase);
        }
      }
    }

    const fieldUnits = new Map();
    for (const unitId of unitScores.keys()) {
      const fieldId = this.index.units.get(unitId).fieldId;
      if (!fieldUnits.has(fieldId)) fieldUnits.set(fieldId, []);
      fieldUnits.get(fieldId).push(unitId);
    }

    const fields = new Map();
    for (const [fieldId, matchedUnits] of fieldUnits) {
      matchedUnits.sort((left, right) => {
        const leftScore = unitScores.get(left);
        const rightScore = unitScores.get(right);
        if (leftScore !== rightScore) return rightScore - leftScore;
        return left.localeCompare(right);
      });
      const rankedScores = matchedUnits.map((unitId) => unitScores.get(unitId));
      const score =
        rankedScores[0] +
        0.3 * rankedScores.slice(1).reduce((total, value) => total + value, 0);
      const best = this.index.units.get(matchedUnits[0]);
      const matchedTerms = [];
      const matchedForms = [];
      const reasons = [];

      for (const unitId of matchedUnits) {
        const unit = this.index.units.get(unitId);
        if (unit.kind === "form") matchedForms.push(unit.text);
        for (const queryTerm of unitTerms.get(unitId) ?? []) {
          matchedTerms.push(queryTerm.term);
          let reason = `${queryTerm.reason}:${queryTerm.term}`;
          if (queryTerm.editDistance !== null) reason += `:d${queryTerm.editDistance}`;
          reasons.push(reason);
        }
        for (const phrase of unitPhrases.get(unitId) ?? []) {
          reasons.push(`phrase:${phrase}`);
        }
      }

      const sourceField = this.index.fields.get(fieldId);
      fields.set(fieldId, {
        fieldId,
        path: sourceField.path,
        language: best.language,
        text: sourceField.text,
        score: round(score),
        matchedTerms: unique(matchedTerms),
        matchedForms: unique(matchedForms),
        reasons: unique(reasons),
      });
    }

    const documentScores = new Map();
    const documentFields = new Map();
    for (const [fieldId, fieldMatch] of fields) {
      const documentId = this.index.fields.get(fieldId).document_id;
      documentScores.set(
        documentId,
        (documentScores.get(documentId) ?? 0) + fieldMatch.score,
      );
      if (!documentFields.has(documentId)) documentFields.set(documentId, []);
      documentFields.get(documentId).push(fieldMatch);
    }

    const rankedDocuments = [...documentScores.entries()]
      .filter(([, score]) => score >= minScore)
      .sort(([leftId, leftScore], [rightId, rightScore]) => {
        if (leftScore !== rightScore) return rightScore - leftScore;
        return leftId.localeCompare(rightId);
      });
    const total = rankedDocuments.length;
    const page = rankedDocuments.slice(offset, offset + limit);
    const hits = page.map(([documentId, score]) => {
      const document = this.index.documents.get(documentId);
      const topFields = [...documentFields.get(documentId)]
        .sort((left, right) => {
          if (left.score !== right.score) return right.score - left.score;
          return left.fieldId.localeCompare(right.fieldId);
        })
        .slice(0, 5);
      return {
        documentId,
        language: document.language,
        score: round(score),
        matchedTerms: unique(topFields.flatMap((field) => field.matchedTerms)),
        fields: topFields,
      };
    });

    return {
      query,
      mode,
      total,
      offset,
      limit,
      hits,
      queryTerms,
      index: this.index.stats,
      tookMs: round(now() - started, 3),
    };
  }
}

function normalizeMode(value) {
  if (value === SearchMode.FUZZY || value === SearchMode.PREFIX || value === SearchMode.EXACT) {
    return value;
  }
  throw new SearchError(`unknown search mode: ${value}`);
}

function normalizeNonNegative(value, name) {
  if (!Number.isInteger(value) || value < 0) {
    throw new SearchError(`${name} must be a non-negative integer`);
  }
  return value;
}

function allowed(unit, languages, paths, formTypes, statuses) {
  if (languages && !languages.has(unit.language)) return false;
  if (paths && !paths.has(unit.path)) return false;
  if (unit.kind === "form" && formTypes && !formTypes.has(unit.formType)) return false;
  return unit.status === null || statuses.has(unit.status);
}

function bm25(frequency, unit, averageLength) {
  const lengthRatio = unit.tokens.length / Math.max(averageLength, 1);
  const denominator =
    frequency + BM25_K1 * (1 - BM25_B + BM25_B * lengthRatio);
  return (frequency * (BM25_K1 + 1)) / denominator;
}

function emptyResponse(query, mode, offset, limit, index, started) {
  return {
    query,
    mode,
    total: 0,
    offset,
    limit,
    hits: [],
    queryTerms: [],
    index,
    tookMs: round(now() - started, 3),
  };
}

function round(value, digits = 6) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function now() {
  return globalThis.performance?.now?.() ?? Date.now();
}

