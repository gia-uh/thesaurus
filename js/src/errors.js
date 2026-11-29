export class BundleError extends Error {
  constructor(message) {
    super(message);
    this.name = "BundleError";
  }
}

export class SearchError extends Error {
  constructor(message) {
    super(message);
    this.name = "SearchError";
  }
}
