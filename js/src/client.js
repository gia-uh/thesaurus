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
    const minShouldMatch = options.minShouldMatch ?? 0;
    if (!Number.isInteger(minShouldMatch) || minShouldMatch < 0) {
      throw new SearchError("minShouldMatch must be a non-negative integer");
    }
    const fieldBoosts = options.fieldBoosts ?? null;
    const stopwords = new Set(options.stopwords ?? []);
    const synonyms = options.synonyms ?? null;
    const phraseSlop = options.phraseSlop ?? 0;
    if (!Number.isInteger(phraseSlop) || phraseSlop < 0) {
      throw new SearchError("phraseSlop must be a non-negative integer");
    }
    const facetKeys = [...new Set(options.facets ?? [])];
    for (const key of facetKeys) {
      if (
        key !== "language" &&
        key !== "field_path" &&
        key !== "form_type" &&
        key !== "status"
      ) {
        throw new SearchError(`unsupported facet: ${key}`);
      }
    }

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
    const remainderTokens = tokenize(remainder).filter(
      (token) => !stopwords.has(token),
    );
    const phraseTokens = phrases.flatMap((phrase) => tokenize(phrase));
    const tokens = unique([...remainderTokens, ...phraseTokens]);
    if (!tokens.length) {
      return emptyResponse(
        query, mode, offset, limit, this.index.stats, started, facetKeys,
      );
    }

    const policy = { ...this.policy, expansionDepth: depth };
    const queryTerms = expandQuery(this.index, tokens, {
      mode,
      expand: options.expand !== false,
      policy,
      synonyms,
    });
    if (!queryTerms.length) {
      return emptyResponse(
        query, mode, offset, limit, this.index.stats, started, facetKeys,
      );
    }

    const unitScores = new Map();
    const unitTerms = new Map();
    const unitPhrases = new Map();
    const documentTokenMatches = new Map();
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
        const boost = fieldBoosts?.[unit.path] ?? 1;
        const score =
          inverseFrequency *
          bm25(frequency, unit, this.index.avgLength) *
          queryTerm.weight *
          unit.weight *
          boost;
        unitScores.set(unitId, (unitScores.get(unitId) ?? 0) + score);
        if (!unitTerms.has(unitId)) unitTerms.set(unitId, []);
        unitTerms.get(unitId).push(queryTerm);
        if (!queryTerm.source.startsWith("concept:")) {
          if (!documentTokenMatches.has(unit.documentId)) {
            documentTokenMatches.set(unit.documentId, new Set());
          }
          documentTokenMatches.get(unit.documentId).add(queryTerm.source);
        }
      }
    }

    if (!unitScores.size) {
      return emptyResponse(
        query, mode, offset, limit, this.index.stats, started, facetKeys,
      );
    }

    for (const unitId of [...unitScores.keys()]) {
      const unit = this.index.units.get(unitId);
      for (const phrase of phrases) {
        if (phraseMatches(unit.tokens, tokenize(phrase), phraseSlop)) {
          unitScores.set(unitId, unitScores.get(unitId) * this.policy.phraseBoost);
          if (!unitPhrases.has(unitId)) unitPhrases.set(unitId, []);
          unitPhrases.get(unitId).push(phrase);
        }
      }
    }

    const documentUnits = new Map();
    for (const unitId of unitScores.keys()) {
      const unit = this.index.units.get(unitId);
      if (!documentUnits.has(unit.documentId)) {
        documentUnits.set(unit.documentId, []);
      }
      documentUnits.get(unit.documentId).push(unitId);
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
          const marker = phraseSlop ? `~${phraseSlop}` : "";
          reasons.push(`phrase${marker}:${phrase}`);
        }
      }

      const sourceField = this.index.fields.get(fieldId);
      const snippetText = snippet(best.text, unique(matchedTerms));
      fields.set(fieldId, {
        fieldId,
        path: sourceField.path,
        language: best.language,
        text: sourceField.text,
        score: round(score),
        matchedTerms: unique(matchedTerms),
        matchedForms: unique(matchedForms),
        reasons: unique(reasons),
        snippet: snippetText,
        highlights: highlights(snippetText, unique(matchedTerms)),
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
      .filter(
        ([documentId, score]) =>
          score >= minScore &&
          (!minShouldMatch ||
            (documentTokenMatches.get(documentId)?.size ?? 0) >= minShouldMatch),
      )
      .sort(([leftId, leftScore], [rightId, rightScore]) => {
        if (leftScore !== rightScore) return rightScore - leftScore;
        return leftId.localeCompare(rightId);
      });
    const facets = Object.fromEntries(facetKeys.map((key) => [key, {}]));
    if (facetKeys.includes("language")) {
      for (const [documentId] of rankedDocuments) {
        const language = this.index.documents.get(documentId).language;
        facets.language[language] = (facets.language[language] ?? 0) + 1;
      }
    }
    if (facetKeys.includes("field_path")) {
      for (const [documentId] of rankedDocuments) {
        for (const field of documentFields.get(documentId)) {
          facets.field_path[field.path] = (facets.field_path[field.path] ?? 0) + 1;
        }
      }
    }
    if (facetKeys.includes("form_type")) {
      for (const [documentId] of rankedDocuments) {
        for (const unitId of documentUnits.get(documentId) ?? []) {
          const unit = this.index.units.get(unitId);
          if (unit.kind === "form" && unit.formType) {
            facets.form_type[unit.formType] = (facets.form_type[unit.formType] ?? 0) + 1;
          }
        }
      }
    }
    if (facetKeys.includes("status")) {
      for (const [documentId] of rankedDocuments) {
        for (const unitId of documentUnits.get(documentId) ?? []) {
          const unit = this.index.units.get(unitId);
          if (unit.kind === "form" && unit.status) {
            facets.status[unit.status] = (facets.status[unit.status] ?? 0) + 1;
          }
        }
      }
    }
    const total = rankedDocuments.length;
    const nextOffset =
      limit > 0 && offset + limit < total ? offset + limit : null;
    const previousOffset = offset > 0 ? Math.max(0, offset - limit) : null;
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
      facets,
      nextOffset,
      previousOffset,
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

function emptyResponse(query, mode, offset, limit, index, started, facets = []) {
  return {
    query,
    mode,
    total: 0,
    offset,
    limit,
    hits: [],
    queryTerms: [],
    facets: Object.fromEntries(facets.map((key) => [key, {}])),
    nextOffset: null,
    previousOffset: null,
    index,
    tookMs: round(now() - started, 3),
  };
}

function phraseMatches(tokens, phrase, slop) {
  if (!phrase.length) return false;
  for (let start = 0; start < tokens.length; start += 1) {
    if (tokens[start] !== phrase[0]) continue;
    let position = start;
    let matched = true;
    for (const expected of phrase.slice(1)) {
      const limit = Math.min(tokens.length, position + slop + 2);
      let nextPosition = null;
      for (let index = position + 1; index < limit; index += 1) {
        if (tokens[index] === expected) {
          nextPosition = index;
          break;
        }
      }
      if (nextPosition === null) {
        matched = false;
        break;
      }
      position = nextPosition;
    }
    if (matched) return true;
  }
  return false;
}

function highlights(snippetText, terms) {
  if (!snippetText) return [];
  const lowered = snippetText.toLocaleLowerCase();
  const spans = [];
  for (const term of terms) {
    let start = 0;
    while (true) {
      const index = lowered.indexOf(term.toLocaleLowerCase(), start);
      if (index < 0) break;
      const end = index + term.length;
      if (!spans.some((span) => index < span.end && end > span.start)) {
        spans.push({ term, start: index, end });
      }
      start = end;
    }
  }
  return spans.sort((left, right) => left.start - right.start || left.end - right.end);
}

function snippet(text, terms, maxChars = 180) {
  const clean = text.split(/\s+/).filter(Boolean).join(" ");
  if (!clean) return null;
  if (clean.length <= maxChars) return clean;
  const lowered = clean.toLocaleLowerCase();
  for (const term of terms) {
    const index = lowered.indexOf(term.toLocaleLowerCase());
    if (index >= 0) {
      const start = Math.max(0, index - 70);
      const end = Math.min(clean.length, start + maxChars);
      return `${start ? "…" : ""}${clean.slice(start, end).trim()}${end < clean.length ? "…" : ""}`;
    }
  }
  return `${clean.slice(0, maxChars).trimEnd()}…`;
}

function round(value, digits = 6) {
  const factor = 10 ** digits;
  return Math.round(value * factor) / factor;
}

function now() {
  return globalThis.performance?.now?.() ?? Date.now();
}

