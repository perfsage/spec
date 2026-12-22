# perfsage-spec

Shared contracts for the PerfSage open-source performance-engineering tools. The products do not share a library. They share versioned JSON Schemas (draft 2020-12) and example fixtures that each product's CI validates against, plus types generated from those schemas and a checker for produced files.

Version 0.1.0 ([CHANGELOG](CHANGELOG.md)).

## Contracts

| Contract | Id | Schema | What it is for | Produced by | Consumed by |
|---|---|---|---|---|---|
| Run Context | `perfsage.run-context/1.0` | `schemas/run-context/1.0.schema.json` | Identity of one load-test run: project, release, environment, testbed, load profile, time window | Reveal CLI and Listener | Reveal server, SignalPilot |
| Project file | `perfsage.perfsage-yaml/0.1` | `schemas/perfsage-yaml/0.1.schema.json` | `perfsage.yaml` in the application repo: scenarios, environments, SLOs, integrations | The user | Reveal, SignalPilot, SLO Reporter, JMeter MCP |
| SignalPilot analysis | `perfsage.signalpilot.analysis/1.0` | `schemas/signalpilot-analysis/1.0.schema.json` | `signalpilot analyze --format json` on stdout | SignalPilot 1.1 and later | JMeter MCP 0.3 and later, Reveal |
| Ingest | `perfsage.ingest/0` | `schemas/ingest/0.schema.json` | One line of a results file (`.ndjson`, `.ndjson.gz`, `.ndjson.zst`): an optional header, then one request per line. A live-run frame is records only | Reveal Listener, `reveal-locust`, `reveal watch`, ingest adapters | Reveal |
| Live run created | `perfsage.live.run-created/0` | `schemas/live-run-created/0.schema.json` | Response to `POST /api/live/runs` | Reveal server | Reveal Listener, `reveal-locust`, `reveal watch` |
| Frame acknowledgement | `perfsage.live.frame-ack/0` | `schemas/live-frame-ack/0.schema.json` | Response to `POST /api/live/runs/{id}/frames` | Reveal server | Reveal Listener, `reveal-locust`, `reveal watch` |
| Live run finished | `perfsage.live.run-finished/0` | `schemas/live-run-finished/0.schema.json` | Response to `POST /api/live/runs/{id}/finish` | Reveal server | Reveal Listener, `reveal-locust`, `reveal watch` |
| Load-test start | `perfsage.loadtest.start/0` | `schemas/loadtest-start/0.schema.json` | Body of `POST /api/loadtest/runs`: Run Context with `sut.k8s.namespace` | Reveal Listener, CI scripts | SignalPilot `ui` |
| Load-test end | `perfsage.loadtest.end/0` | `schemas/loadtest-end/0.schema.json` | Body of `POST /api/loadtest/runs/{run_id}/end`, or empty | Reveal Listener, CI scripts | SignalPilot `ui` |
| Load-test started | `perfsage.loadtest.started/0` | `schemas/loadtest-started/0.schema.json` | Response to the start request | SignalPilot `ui` | Reveal Listener, CI scripts |
| Load-test ended | `perfsage.loadtest.ended/0` | `schemas/loadtest-ended/0.schema.json` | Response to the end request | SignalPilot `ui` | Reveal Listener, CI scripts |
| Load-test status | `perfsage.loadtest.status/0` | `schemas/loadtest-status/0.schema.json` | Response to `GET /api/loadtest/runs/{run_id}` | SignalPilot `ui` | Reveal Listener, CI scripts |

The table shows the intended roles. [docs/compatibility.md](docs/compatibility.md) records what is built today. The HTTP endpoints, sequencing and retry rules are in [docs/protocols.md](docs/protocols.md) (wire protocols v0). The bodies of `GET /api/live/runs`, `GET /api/live/runs/{id}` and the live-run event stream are not specified yet and have no schema.

The ingest and load-test start schemas embed a copy of Run Context in `$defs.run_context` so that every schema stays self-contained; `tools/sync_schemas.py` refreshes the copies and CI fails when they drift.

## Rules the schemas cannot express

- **Unknown properties are allowed everywhere.** Consumers ignore them, and preserve them when they store, rewrite or forward a document. Typed models must keep extra fields (`serde(flatten)`, pydantic `extra="allow"`, Jackson `@JsonAnySetter`).
- **Omit, do not null.** In Run Context, leave unset fields out. `null` is valid only for `window.end` and the numeric `load_profile` fields.
- **Timestamps** are RFC 3339 with an offset. A `pattern` enforces the shape everywhere; only `format` assertion rejects impossible dates such as `2026-02-30`, so enable it. `window.end` must not precede `window.start`.
- **Ingest `t` is the request start** in Unix epoch milliseconds; a tool that logs completion time subtracts the elapsed time before writing it. A line with a `schema` key is the header, and only line 1 of a file may be one. Live-run frames carry no header.
- **Integers are integers.** `12.0` is not an integer in any contract, and every integer fits a signed 64-bit integer (the schemas set `maximum` to 9223372036854775807). JSON Schema validators accept `12.0` as an integer by default; `conform.py` does not.
- **Strings are Unicode text.** An escaped unpaired surrogate such as `"\udc80"` is valid JSON syntax but not text, and every contract rejects it.
- **Numbers are finite.** `NaN` and `Infinity` are not JSON and are invalid in every contract. pydantic's `model_dump(mode="json")` keeps them as floats and `json.dumps` writes them out, so producers must remove or replace them and should serialise with `allow_nan=False`.
- **`load_profile.declared_model` is declared, never inferred.** Absent means `unknown`.
- **SLOs live only in `perfsage.yaml`.** `window` defaults to `steady-state`; validators do not fill in defaults, so consumers must. `percentile_method` is required for `p50`, `p90`, `p95` and `p99`.
- **`perfsage.yaml` never contains webhook URLs.** `url_env` names the environment variable that holds the URL.
- **Warn on unknown keys in `perfsage.yaml`.** The schemas stay open by design, so a typo passes validation: `slo:` instead of `slos:` is a valid file that defines no SLOs. Producers and CLIs should warn on every key they do not recognise.
- **`field_sources`** values are `probe`, `ci`, `signalpilot`, `manual`, `flag` or `derived` (computed from the results file).

## Versioning

- Document contracts (Run Context, the SignalPilot analysis) have ids ending in `<major>.<minor>`, such as `perfsage.run-context/1.0`.
- Wire-protocol v0 messages (`perfsage.ingest/0`, `perfsage.live.*/0`, `perfsage.loadtest.*/0`) carry **only a major**. Version 0 changes additively, by new optional properties, without a new id; anything else, including a new value for a closed enum such as `loadtest-status` `state`, needs `/1`. See [docs/protocols.md](docs/protocols.md#versioning).
- **Minor versions are additive only:** new optional properties. Existing properties are never removed, renamed, retyped, made required or given a new meaning.
- **Consumers ignore unknown fields** and accept any later minor of a major they support. The 1.x schemas accept `…/1.<n>` in `schema` for this reason; producers write the exact version they implement.
- **A breaking change means a new major id** and a new schema file. Adding a value to a closed `enum`, or a new evidence `type`, is breaking. `signal.source` and `signal.kind` are open strings, so new collectors and signals are not.
- `perfsage.yaml` is `0.x`: `version` must be exactly `0.1`, and a later `0.x` may break it. Each version gets its own schema file.
- Only `0.1` may be written as a number (`version: 0.1` or `version: "0.1"`). Later versions must be quoted strings, because YAML reads `0.10` as the number `0.1`.

## Validating in a product's CI

Pin this repository to a tag, then run the checker on files your product really produced:

```bash
uv run perfsage-spec/tools/conform.py ingest out/results.ndjson.zst
```

It applies the schema with `date-time` format assertion plus the rules the schemas cannot express (encoding, finite numbers, duplicate keys, window order, NDJSON framing), and exits 0, 1 (does not conform) or 2 (usage or I/O error). Consumers parse every `examples/<contract>/valid/` file, keep the `x_` keys, and reject the `invalid/` ones. [docs/conformance.md](docs/conformance.md) has the full guide, GitHub Actions and GitLab snippets, and the per-contract notes.

## Generated types

`types/` holds types generated from the schemas: serde for Rust, pydantic v2 for Python and Jackson for Java. They keep unknown properties, keep absent and `null` apart where the contract does, and check shape (required fields, JSON types, enums, union tags); value rules such as patterns and minimums stay with the schema. Install instructions and the contract-to-type table are in [docs/conformance.md](docs/conformance.md#using-the-generated-types). Nothing is published to a package registry yet.

## Developing

Needs [uv](https://docs.astral.sh/uv/); the Rust and Java targets also need cargo and Maven with JDK 17 or later. The Makefile pins the Python tool versions, CI pins the Rust toolchain, and `types/rust/Cargo.lock` is committed (lockfile version 3, readable by the minimum supported Rust 1.74).

| Command | What it does |
|---|---|
| `make test` | Schema, fixture and checker tests, the drift check and the pydantic round trips |
| `make test-rust` | `cargo fmt --check`, `clippy -D warnings` and the Rust round trips |
| `make test-java` | Java compile with `-Xlint:all -Werror` and the Java round trips |
| `make typecheck` | `mypy --strict` over the tools, tests and Python types |
| `make generate` | Re-embed Run Context, then regenerate all types |
| `make check-generated` | Fail if an embedded copy or a generated file is out of date |
| `make ci` | Everything above except `generate` |

Every schema change starts with a fixture: see [examples/README.md](examples/README.md). After changing a schema, run `make generate` and commit the regenerated types with it.

## License

[MIT](LICENSE)
