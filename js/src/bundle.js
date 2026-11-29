import { BundleError } from "./errors.js";

const TEXT_FILES = new Set([
  "manifest.json",
  "documents.jsonl",
  "fields.jsonl",
  "forms.jsonl",
  "concepts.jsonl",
  "relations.jsonl",
  "links.jsonl",
  "views.json",
]);

const decoder = new TextDecoder();

export async function loadBundle(input) {
  if (typeof DecompressionStream === "undefined") {
    throw new BundleError(
      "this browser does not support DecompressionStream('gzip')",
    );
  }
  const stream = toStream(input);
  let decompressed;
  try {
    decompressed = stream.pipeThrough(new DecompressionStream("gzip"));
  } catch (error) {
    throw new BundleError(`cannot decompress bundle: ${error.message}`);
  }
  const source = new ByteSource(decompressed);
  try {
    const files = await readTar(source);
    return parseBundle(files);
  } catch (error) {
    if (error instanceof BundleError) throw error;
    throw new BundleError(`invalid artifact bundle: ${error.message}`);
  } finally {
    await source.cancel();
  }
}

function toStream(input) {
  if (input instanceof Response) {
    if (!input.body) throw new BundleError("the response has no body");
    return input.body;
  }
  if (input instanceof ReadableStream) return input;
  if (typeof Blob !== "undefined" && input instanceof Blob) return input.stream();
  if (input instanceof ArrayBuffer) return new Blob([input]).stream();
  if (ArrayBuffer.isView(input)) return new Blob([input]).stream();
  throw new BundleError(
    "expected a Response, ReadableStream, Blob, ArrayBuffer, or Uint8Array",
  );
}

class ByteSource {
  constructor(stream) {
    this.reader = stream.getReader();
    this.chunks = [];
    this.length = 0;
    this.done = false;
  }

  async fill(count) {
    while (this.length < count && !this.done) {
      const { done, value } = await this.reader.read();
      if (done) {
        this.done = true;
        break;
      }
      if (value && value.length) {
        this.chunks.push(value);
        this.length += value.length;
      }
    }
  }

  async read(count) {
    if (count === 0) return new Uint8Array(0);
    await this.fill(count);
    if (this.length < count) throw new BundleError("truncated tar stream");
    const output = new Uint8Array(count);
    let offset = 0;
    while (offset < count) {
      const chunk = this.chunks[0];
      const take = Math.min(chunk.length, count - offset);
      output.set(chunk.subarray(0, take), offset);
      offset += take;
      this.length -= take;
      if (take === chunk.length) this.chunks.shift();
      else this.chunks[0] = chunk.subarray(take);
    }
    return output;
  }

  async discard(count) {
    await this.fill(count);
    if (this.length < count) throw new BundleError("truncated tar stream");
    let remaining = count;
    while (remaining > 0) {
      const chunk = this.chunks[0];
      const take = Math.min(chunk.length, remaining);
      remaining -= take;
      this.length -= take;
      if (take === chunk.length) this.chunks.shift();
      else this.chunks[0] = chunk.subarray(take);
    }
  }

  async cancel() {
    try {
      await this.reader.cancel();
    } catch {
      // The stream may already be closed.
    }
    this.reader.releaseLock();
  }
}

async function readTar(source) {
  const files = new Map();
  const seen = new Set();

  while (true) {
    const header = await source.read(512);
    if (header.every((byte) => byte === 0)) break;

    const name = decodeField(header, 0, 100);
    const prefix = decodeField(header, 345, 500);
    const size = parseSize(header.subarray(124, 136));
    const type = header[156] === 0 ? "0" : String.fromCharCode(header[156]);
    const fullName = prefix ? `${prefix}/${name}` : name;
    const padding = (512 - (size % 512)) % 512;

    if (type === "5") {
      await source.discard(size);
      await source.discard(padding);
      continue;
    }
    if (type !== "0") {
      throw new BundleError(`unsupported tar member type ${type} for ${fullName}`);
    }

    validateName(fullName);
    if (seen.has(fullName)) {
      throw new BundleError(`duplicate bundle member: ${fullName}`);
    }
    seen.add(fullName);

    if (TEXT_FILES.has(fullName)) {
      const content = await source.read(size);
      files.set(fullName, decoder.decode(content));
    } else {
      await source.discard(size);
    }
    await source.discard(padding);
  }
  return files;
}

function parseBundle(files) {
  const manifestText = files.get("manifest.json");
  if (!manifestText) throw new BundleError("bundle does not contain manifest.json");
  let manifest;
  try {
    manifest = JSON.parse(manifestText);
  } catch (error) {
    throw new BundleError(`invalid manifest.json: ${error.message}`);
  }
  if (!manifest || typeof manifest !== "object") {
    throw new BundleError("manifest.json must be an object");
  }
  if (manifest.format_version !== "1.0") {
    throw new BundleError(`unsupported artifact format: ${manifest.format_version}`);
  }

  const bundle = {
    manifest,
    documents: parseJsonl(files, "documents.jsonl"),
    fields: parseJsonl(files, "fields.jsonl"),
    forms: parseJsonl(files, "forms.jsonl"),
    concepts: parseJsonl(files, "concepts.jsonl"),
    relations: parseJsonl(files, "relations.jsonl"),
    links: parseJsonl(files, "links.jsonl"),
    views: parseJson(files, "views.json") ?? [],
  };
  if (!Array.isArray(bundle.views)) {
    throw new BundleError("views.json must contain a list");
  }
  return bundle;
}

function parseJsonl(files, name) {
  const text = files.get(name);
  if (text === undefined) return [];
  const records = [];
  let lineNumber = 0;
  for (const line of text.split(/\r?\n/)) {
    lineNumber += 1;
    if (!line.trim()) continue;
    try {
      records.push(JSON.parse(line));
    } catch (error) {
      throw new BundleError(`${name} line ${lineNumber}: ${error.message}`);
    }
  }
  return records;
}

function parseJson(files, name) {
  const text = files.get(name);
  if (text === undefined) return null;
  try {
    return JSON.parse(text);
  } catch (error) {
    throw new BundleError(`${name}: ${error.message}`);
  }
}

function decodeField(header, start, end) {
  return decoder
    .decode(header.subarray(start, end))
    .replace(/\0.*$/, "")
    .trim();
}

function parseSize(bytes) {
  const raw = decoder
    .decode(bytes)
    .replace(/\0.*$/, "")
    .trim();
  if (!raw) return 0;
  if (!/^[0-7]+$/.test(raw)) throw new BundleError("invalid tar member size");
  return Number.parseInt(raw, 8);
}

function validateName(name) {
  if (
    !name ||
    name.startsWith("/") ||
    name.includes("\\") ||
    name.split("/").some((part) => part === "..")
  ) {
    throw new BundleError(`unsafe bundle member: ${name}`);
  }
}
