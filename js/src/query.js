import { MatchReason, SearchMode } from "./constants.js";
import {
  candidatePool,
  damerauLevenshtein,
  similarity,
} from "./fuzzy.js";
import { tokenize } from "./text.js";

const PRIORITY = {
  [MatchReason.EXACT]: 4,
  [MatchReason.PREFIX]: 3,
  [MatchReason.FUZZY]: 2,
  [MatchReason.EXPANSION]: 1,
  [MatchReason.SYNONYM]: 1,
};

export function expandQuery(index, tokens, { mode, expand, policy, synonyms }) {
  const terms = new Map();

  function add(term) {
    const existing = terms.get(term.term);
    if (!existing) {
      terms.set(term.term, term);
      return;
    }
    if (
      PRIORITY[term.reason] > PRIORITY[existing.reason] ||
      (PRIORITY[term.reason] === PRIORITY[existing.reason] &&
        term.weight > existing.weight)
    ) {
      terms.set(term.term, term);
    }
  }

  for (const token of tokens) {
    if (index.postings.has(token)) {
      add({
        term: token,
        weight: 1,
        reason: MatchReason.EXACT,
        source: token,
        editDistance: null,
        similarity: null,
        conceptId: null,
      });
    }

    if (mode === SearchMode.FUZZY || mode === SearchMode.PREFIX) {
      for (const term of prefixTerms(index, token, policy.maxPrefixTerms)) {
        add({
          term,
          weight: 0.85,
          reason: MatchReason.PREFIX,
          source: token,
          editDistance: null,
          similarity: null,
          conceptId: null,
        });
      }
    }

    if (mode === SearchMode.FUZZY) {
      for (const [term, distance, score] of fuzzyTerms(index, token, policy)) {
        add({
          term,
          weight: 0.6 * score,
          reason: MatchReason.FUZZY,
          source: token,
          editDistance: distance,
          similarity: Number(score.toFixed(6)),
          conceptId: null,
        });
      }
    }
  }

  if (mode === SearchMode.FUZZY && synonyms) {
    for (const token of tokens) {
      for (const synonym of synonyms[token] ?? []) {
        for (const term of tokenize(synonym)) {
          if (index.postings.has(term)) {
            add({
              term,
              weight: 0.6,
              reason: MatchReason.SYNONYM,
              source: token,
              editDistance: null,
              similarity: null,
              conceptId: null,
            });
          }
        }
      }
    }
  }

  if (mode === SearchMode.FUZZY && expand) {
    for (const expansion of index.expansionTerms(
      tokens,
      policy.expansionDepth,
      policy.maxExpansions,
    )) {
      add({
        term: expansion.term,
        weight: expansion.weight,
        reason: MatchReason.EXPANSION,
        source: `concept:${expansion.source}`,
        editDistance: null,
        similarity: null,
        conceptId: expansion.conceptId,
      });
    }
  }

  return [...terms.values()].sort((left, right) => {
    if (left.weight !== right.weight) return right.weight - left.weight;
    return left.term.localeCompare(right.term);
  });
}

function prefixTerms(index, token, limit) {
  if (token.length < 3) return [];
  const position = lowerBound(index.vocabulary, token);
  const candidates = [];
  for (let indexPosition = position; indexPosition < index.vocabulary.length; indexPosition += 1) {
    const term = index.vocabulary[indexPosition];
    if (!term.startsWith(token)) break;
    if (term !== token) {
      candidates.push(term);
      if (candidates.length >= 200) break;
    }
  }
  candidates.sort((left, right) => {
    if (left.length !== right.length) return left.length - right.length;
    const leftDf = index.termDf.get(left) ?? 0;
    const rightDf = index.termDf.get(right) ?? 0;
    if (leftDf !== rightDf) return rightDf - leftDf;
    return left.localeCompare(right);
  });
  return candidates.slice(0, limit);
}

function fuzzyTerms(index, token, policy) {
  if (Array.from(token).length < 5 || /\p{N}/u.test(token)) return [];
  let allowed = Array.from(token).length <= 7 ? 1 : 2;
  allowed = Math.min(allowed, policy.maxEdits);
  if (allowed <= 0) return [];

  const results = [];
  for (const term of candidatePool(index.trigramIndex, token)) {
    if (term.startsWith(token)) continue;
    const distance = damerauLevenshtein(token, term, allowed);
    if (distance > allowed) continue;
    const score = similarity(token, term, distance);
    if (score < policy.minSimilarity) continue;
    results.push([term, distance, score]);
  }
  results.sort((left, right) => {
    if (left[1] !== right[1]) return left[1] - right[1];
    if (left[2] !== right[2]) return right[2] - left[2];
    const leftDf = index.termDf.get(left[0]) ?? 0;
    const rightDf = index.termDf.get(right[0]) ?? 0;
    if (leftDf !== rightDf) return rightDf - leftDf;
    return left[0].localeCompare(right[0]);
  });
  const preferred = results.some((result) => result[1] === 1)
    ? results.filter((result) => result[1] === 1)
    : results;
  return preferred.slice(0, policy.maxFuzzyTerms);
}

function lowerBound(values, target) {
  let low = 0;
  let high = values.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (values[middle] < target) low = middle + 1;
    else high = middle;
  }
  return low;
}
