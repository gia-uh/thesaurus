import { BundleError, SearchClient, SearchError, SearchMode } from "../index.js";

const output = document.getElementById("output");
const lines = [];
let passed = 0;
let failed = 0;

function check(name, condition, detail = "") {
  if (condition) {
    passed += 1;
    lines.push(`ok   ${name}`);
  } else {
    failed += 1;
    lines.push(`FAIL ${name}${detail ? `: ${detail}` : ""}`);
  }
}

function equal(name, actual, expected) {
  check(
    name,
    JSON.stringify(actual) === JSON.stringify(expected),
    `expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
  );
}

function ids(response) {
  return response.hits.map((hit) => hit.documentId);
}

async function main() {
  const bundleResponse = await fetch("./fixtures/search-demo.tar.gz");
  check("bundle fetch", bundleResponse.ok);
  const client = await SearchClient.fromBundle(bundleResponse);

  equal("manifest id", client.manifest.artifact_id, "search-demo");

  const buffer = await (await fetch("./fixtures/search-demo.tar.gz")).arrayBuffer();
  const fromBuffer = await SearchClient.fromBundle(buffer);
  equal(
    "ArrayBuffer bundle input",
    fromBuffer.manifest.artifact_id,
    "search-demo",
  );
  const fromBlob = await SearchClient.fromBundle(new Blob([buffer]));
  equal("Blob bundle input", fromBlob.stats.documents, 4);

  const emptyResponse = await fetch("./fixtures/empty-layers.tar.gz");
  const emptyClient = await SearchClient.fromBundle(emptyResponse);
  equal("field-only forms", emptyClient.stats.forms, 0);
  equal(
    "field-only search",
    emptyClient.search("robotica", { mode: "exact" }).hits[0]?.documentId,
    "doc-1",
  );
  equal("document count", client.stats.documents, 4);
  equal("field count", client.stats.fields, 8);
  check("term index", client.stats.terms > 0);

  const fuzzy = client.search("robtóica");
  equal("default mode is fuzzy", fuzzy.mode, SearchMode.FUZZY);
  equal("typo hits the right document", fuzzy.hits[0]?.documentId, "doc-1");
  check(
    "fuzzy reason and distance",
    fuzzy.queryTerms.some(
      (term) => term.reason === "fuzzy" && term.editDistance === 1,
    ),
  );

  equal(
    "exact mode rejects typos",
    client.search("robtóica", { mode: "exact" }).total,
    0,
  );
  const exact = client.search("robotica", { mode: "exact" });
  equal("exact mode finds the token", ids(exact), ["doc-1"]);
  check(
    "exact mode only uses exact terms",
    exact.queryTerms.every((term) => term.reason === "exact"),
  );

  equal(
    "prefix mode completes partial words",
    ids(client.search("pabell", { mode: "prefix" })),
    ["doc-1"],
  );
  equal(
    "exact mode rejects partial words",
    client.search("pabell", { mode: "exact" }).total,
    0,
  );
  equal(
    "prefix mode does not fix typos",
    client.search("robtóica", { mode: "prefix" }).total,
    0,
  );

  const expanded = client.search("robotica");
  const exactExpanded = client.search("robotica", { mode: "exact" });
  check(
    "fuzzy mode expands concepts",
    expanded.queryTerms.some((term) => term.reason === "expansion"),
  );
  check("expansion reaches the related document", ids(expanded).includes("doc-3"));
  check("exact mode does not expand", !ids(exactExpanded).includes("doc-3"));
  check(
    "expansion can be disabled",
    !ids(client.search("robotica", { expand: false })).includes("doc-3"),
  );

  const phrase = client.search('"energia solar"', { mode: "exact" });
  equal("phrase boost finds the document", phrase.hits[0]?.documentId, "doc-2");
  check(
    "phrase reason is reported",
    phrase.hits[0].fields.some((field) =>
      field.reasons.includes("phrase:energia solar"),
    ),
  );

  equal(
    "language filter",
    ids(client.search("robotics", { mode: "exact", language: "en" })),
    ["doc-4"],
  );
  equal(
    "language filter excludes other languages",
    client.search("robotics", { mode: "exact", language: "es" }).total,
    0,
  );
  equal(
    "view filter",
    client.search("robotics", { mode: "exact", view: "es-only" }).total,
    0,
  );

  equal(
    "rejected forms are hidden by default",
    client.search("rechazado", { mode: "exact" }).total,
    0,
  );
  equal(
    "rejected forms can be requested",
    ids(
      client.search("rechazado", {
        mode: "exact",
        statuses: ["rejected"],
      }),
    ),
    ["doc-2"],
  );
  equal(
    "approved-only view hides rejected forms",
    client.search("rechazado", { mode: "exact", view: "approved-only" }).total,
    0,
  );

  const paged = client.search("drones", { mode: "exact", limit: 1, offset: 1 });
  equal("pagination total", paged.total, 3);
  equal("pagination page size", paged.hits.length, 1);

  equal(
    "unknown mode is rejected",
    (() => {
      try {
        client.search("robotica", { mode: "nope" });
        return false;
      } catch (error) {
        return error.name === "SearchError";
      }
    })(),
    true,
  );

  equal(
    "invalid bundle is rejected",
    await (async () => {
      try {
        await SearchClient.fromBundle(new Uint8Array([1, 2, 3]));
        return false;
      } catch (error) {
        return error instanceof BundleError;
      }
    })(),
    true,
  );

  const conformanceCases = await (
    await fetch("../../tests/conformance/cases.json")
  ).json();
  const conformanceBundle = await fetch(
    "../../tests/conformance/artifact.tar.gz",
  );
  const conformanceClient = await SearchClient.fromBundle(conformanceBundle);
  for (const testCase of conformanceCases) {
    const options = {
      mode: testCase.mode ?? "fuzzy",
      language: testCase.language,
      view: testCase.view,
      limit: testCase.limit ?? 10,
      offset: testCase.offset ?? 0,
      statuses: testCase.statuses,
    };
    const response = conformanceClient.search(testCase.query, options);
    const resultIds = response.hits.map((hit) => hit.documentId);
    const match = testCase.match ?? "equals";
    if (match === "equals") {
      equal(`conformance:${testCase.id}`, resultIds, testCase.expected);
    } else if (match === "contains") {
      check(
        `conformance:${testCase.id}`,
        testCase.expected.every((id) => resultIds.includes(id)),
        JSON.stringify(resultIds),
      );
    } else if (match === "excludes") {
      check(
        `conformance:${testCase.id}`,
        testCase.expected.every((id) => !resultIds.includes(id)),
        JSON.stringify(resultIds),
      );
    } else if (match === "count") {
      equal(`conformance:${testCase.id}:total`, response.total, testCase.expected_total);
      equal(`conformance:${testCase.id}:count`, resultIds.length, testCase.expected_count);
    } else {
      check(`conformance:${testCase.id}`, false, `unknown match ${match}`);
    }
  }

  const baseScore = client.search("robotica", { mode: "exact" });
  const boostedScore = client.search("robotica", {
    mode: "exact",
    fieldBoosts: { title: 5 },
  });
  const baseTitle = baseScore.hits
    .find((hit) => hit.documentId === "doc-1")
    ?.fields.find((field) => field.path === "title")?.score;
  const boostedTitle = boostedScore.hits
    .find((hit) => hit.documentId === "doc-1")
    ?.fields.find((field) => field.path === "title")?.score;
  check("field boost increases score", boostedTitle > baseTitle);
  check(
    "snippet is present",
    baseScore.hits.some((hit) => hit.fields.some((field) => field.snippet)),
  );

  const facets = client.search("drones", {
    mode: "exact",
    facets: ["language", "field_path"],
  });
  equal("language facet", facets.facets.language, { es: 2, en: 1 });
  check("field path facet", Object.keys(facets.facets.field_path).length > 0);
  equal(
    "min should match rejects partial matches",
    client.search("robotica solar", { mode: "exact", minShouldMatch: 2 }).total,
    0,
  );
  check(
    "min should match keeps partial matches",
    client.search("robotica solar", { mode: "exact", minShouldMatch: 1 }).total >= 2,
  );
  equal(
    "unsupported facet is rejected",
    (() => {
      try {
        client.search("drones", { facets: ["nope"] });
        return false;
      } catch (error) {
        return error instanceof SearchError;
      }
    })(),
    true,
  );

  const stopped = client.search("drones para exteriores", {
    mode: "exact",
    stopwords: ["para"],
  });
  check(
    "stopwords remove query tokens",
    stopped.queryTerms.every((term) => term.term !== "para"),
  );

  const synonyms = client.search("robots", {
    mode: "fuzzy",
    synonyms: { robots: ["drones"] },
  });
  check(
    "synonyms add query terms",
    synonyms.queryTerms.some((term) => term.reason === "synonym"),
  );

  const noSlop = client.search('"drones exteriores"', { mode: "exact" });
  const slop = client.search('"drones exteriores"', {
    mode: "exact",
    phraseSlop: 1,
  });
  check(
    "phrase slop matches",
    slop.hits.some((hit) =>
      hit.fields.some((field) =>
        field.reasons.some((reason) => reason.startsWith("phrase~1")),
      ),
    ),
  );
  check(
    "without phrase slop no phrase match",
    !noSlop.hits.some((hit) =>
      hit.fields.some((field) =>
        field.reasons.some((reason) => reason.startsWith("phrase~")),
      ),
    ),
  );

  check(
    "highlight spans are present",
    baseScore.hits.some((hit) =>
      hit.fields.some((field) => field.highlights.length > 0),
    ),
  );

  const extraFacets = client.search("drones", {
    mode: "exact",
    facets: ["form_type", "status"],
  });
  check("form type facet", (extraFacets.facets.form_type?.term ?? 0) >= 1);
  check("status facet", (extraFacets.facets.status?.proposed ?? 0) >= 1);

  const page = client.search("drones", { mode: "exact", limit: 1, offset: 0 });
  equal("next offset", page.nextOffset, 1);
  equal("previous offset first page", page.previousOffset, null);
  equal(
    "previous offset second page",
    client.search("drones", { mode: "exact", limit: 1, offset: 1 })
      .previousOffset,
    0,
  );

  const summary = `${failed ? "FAIL" : "PASS"} ${passed} passed, ${failed} failed`;
  output.textContent = `${lines.join("\n")}\n\n${summary}`;
  document.documentElement.dataset.result = failed ? "failed" : "passed";
}

main().catch((error) => {
  output.textContent = `${lines.join("\n")}\n\nFAIL uncaught: ${error.stack || error}`;
  document.documentElement.dataset.result = "failed";
});
