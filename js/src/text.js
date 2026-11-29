const WORD = /[\p{L}\p{N}_]+/gu;
const NON_WORD = /[^\p{L}\p{N}_]+/gu;
const MARKS = /\p{M}+/gu;
const QUOTED = /"([^"]+)"/g;

export function normalize(value) {
  return String(value)
    .normalize("NFKD")
    .replace(MARKS, "")
    .toLowerCase()
    .replace(NON_WORD, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function tokenize(value) {
  const normalized = normalize(value);
  return normalized ? normalized.match(WORD) ?? [] : [];
}

export function normalizeText(value) {
  return normalize(value);
}

export function extractPhrases(query) {
  const phrases = [];
  const remainder = query.replace(QUOTED, (_, phrase) => {
    const normalized = normalizeText(phrase);
    if (normalized) phrases.push(normalized);
    return " ";
  });
  return { remainder, phrases };
}

export function unique(values) {
  return [...new Set(values)];
}
