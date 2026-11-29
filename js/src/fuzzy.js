export function trigrams(term) {
  const characters = Array.from(`^${term}$`);
  const grams = new Set();
  for (let index = 0; index < characters.length - 2; index += 1) {
    grams.add(characters.slice(index, index + 3).join(""));
  }
  return grams;
}

export function damerauLevenshtein(left, right, maxDistance = 2) {
  if (left === right) return 0;
  const first = Array.from(left);
  const second = Array.from(right);
  if (Math.abs(first.length - second.length) > maxDistance) {
    return maxDistance + 1;
  }
  if (!first.length) {
    return second.length <= maxDistance ? second.length : maxDistance + 1;
  }
  if (!second.length) {
    return first.length <= maxDistance ? first.length : maxDistance + 1;
  }

  const bound = maxDistance + 1;
  const columns = second.length + 1;
  let previousPrevious = new Array(columns).fill(bound);
  let previous = new Array(columns).fill(bound);
  for (let index = 0; index <= Math.min(second.length, maxDistance); index += 1) {
    previous[index] = index;
  }

  for (let row = 1; row <= first.length; row += 1) {
    const current = new Array(columns).fill(bound);
    current[0] = row;
    const start = Math.max(1, row - maxDistance);
    const end = Math.min(second.length, row + maxDistance);
    let rowMinimum = row <= maxDistance ? current[0] : bound;

    for (let column = start; column <= end; column += 1) {
      const cost = first[row - 1] === second[column - 1] ? 0 : 1;
      let value = Math.min(
        previous[column] + 1,
        current[column - 1] + 1,
        previous[column - 1] + cost,
      );
      if (
        row > 1 &&
        column > 1 &&
        first[row - 1] === second[column - 2] &&
        first[row - 2] === second[column - 1]
      ) {
        value = Math.min(value, previousPrevious[column - 2] + 1);
      }
      current[column] = value;
      rowMinimum = Math.min(rowMinimum, value);
    }

    if (rowMinimum > maxDistance) return bound;
    previousPrevious = previous;
    previous = current;
  }

  return previous[second.length];
}

export function similarity(left, right, distance) {
  const longest = Math.max(left.length, right.length, 1);
  return Math.max(0, 1 - distance / longest);
}

export function candidatePool(trigramIndex, token, limit = 50) {
  const counts = new Map();
  const grams = trigrams(token);
  for (const gram of grams) {
    for (const term of trigramIndex.get(gram) ?? []) {
      counts.set(term, (counts.get(term) ?? 0) + 1);
    }
  }
  if (!counts.size) return [];
  const minimum = Math.max(1, Math.floor(grams.size / 3));
  const ranked = [...counts.entries()]
    .filter(([term, count]) => count >= minimum && term !== token)
    .sort(([leftTerm, leftCount], [rightTerm, rightCount]) => {
      if (leftCount !== rightCount) return rightCount - leftCount;
      if (leftTerm.length !== rightTerm.length) return leftTerm.length - rightTerm.length;
      return leftTerm.localeCompare(rightTerm);
    });
  return ranked.slice(0, limit).map(([term]) => term);
}
