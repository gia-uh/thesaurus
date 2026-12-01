export const SearchMode = Object.freeze({
  FUZZY: "fuzzy",
  PREFIX: "prefix",
  EXACT: "exact",
});

export const MatchReason = Object.freeze({
  EXACT: "exact",
  PREFIX: "prefix",
  FUZZY: "fuzzy",
  EXPANSION: "expansion",
  SYNONYM: "synonym",
  PHRASE: "phrase",
});

export const DEFAULT_POLICY = Object.freeze({
  maxEdits: 2,
  minSimilarity: 0.75,
  maxPrefixTerms: 6,
  maxFuzzyTerms: 3,
  maxExpansions: 12,
  expansionDepth: 1,
  phraseBoost: 1.5,
});
