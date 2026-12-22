# Changelog

## 0.1.0 (2026-12-22)

- Run Context `perfsage.run-context/1.0`.
- Project file `perfsage.yaml` version `0.1`.
- SignalPilot analysis envelope `perfsage.signalpilot.analysis/1.0`.
- Wire protocols v0 ([docs/protocols.md](docs/protocols.md)) and their message schemas:
  - Ingest NDJSON line `perfsage.ingest/0` (optional header with an embedded Run Context, then one request per line).
  - Reveal live-run responses `perfsage.live.run-created/0`, `perfsage.live.frame-ack/0`, `perfsage.live.run-finished/0`.
  - SignalPilot load-test mode `perfsage.loadtest.start/0`, `perfsage.loadtest.end/0` (requests) and `perfsage.loadtest.started/0`, `perfsage.loadtest.ended/0`, `perfsage.loadtest.status/0` (responses).
- Valid and invalid fixtures for every contract; each invalid fixture fails for exactly one reason.
- `tools/conform.py`: a single-file checker for produced files (schema with format assertion, UTF-8, finite numbers, duplicate keys, window order, NDJSON framing and gzip/zstd for ingest, unknown-key warnings for `perfsage.yaml`). Exit status 0, 1 or 2.
- `tools/sync_schemas.py` keeps the Run Context copies embedded in the ingest and load-test start schemas identical to the source.
- Generated types from the schemas: Rust (serde), Python (pydantic v2) and Java (Jackson), with `make generate`, a drift check, and round-trip tests over every valid fixture in each language. Not published to a registry.
- [Conformance guide](docs/conformance.md), [good first adapters](docs/good-first-adapters.md) and a GitHub Actions workflow.

Not specified in this release: the bodies of `GET /api/live/runs`, `GET /api/live/runs/{id}` and the live-run event stream.
