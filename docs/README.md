# Thesaurus documentation

Thesaurus compiles a corpus into a portable, multilingual lexical search
artifact. LLMs and embeddings are construction-time dependencies; the artifact
and search runtimes are model-free.

## Start here

- [Quickstart](quickstart.md): install, build, validate, search, and serve.
- [Configuration](configuration.md): every configuration section and default.
- [CLI reference](cli.md): all commands and options.
- [Python API](python-api.md): `Compiler`, `Artifact`, `SearchClient`.
- [HTTP API](http-api.md): Build API and Artifact API.
- [Artifact format](artifact-format.md): layers, IDs, manifest, bundles.
- [Search](search.md): fuzzy, prefix, exact, ranking, Python and browser.
- [Review](review.md): approve/reject forms and create a new artifact.
- [Evaluation](evaluation.md): Python/JS conformance and hard queries.
- [Troubleshooting](troubleshooting.md): common failures and fixes.

## Examples

Runnable examples are in [`../examples`](../examples/README.md):

- compile from a config;
- read an artifact;
- search from Python;
- export a bundle;
- search from a browser with a local file;
- call the Build API with `curl`.

## Design

The consolidated design and MVP specification is in
[`spec.md`](spec.md). Release notes are in [`releases/`](releases/).
