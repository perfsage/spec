# PerfSage wire protocols v0

Contracts between products. Additive changes only; receivers ignore unknown fields.

## Versioning

Message ids carry only a major: `perfsage.ingest/0`, `perfsage.live.frame-ack/0`. Within a major,
changes are additive: new optional properties, which receivers ignore until they support them.
Anything else (removing, renaming or retyping a property, making one required, or adding a value
to a closed enum such as the load-test `state`) needs the next major, `/1`. The JSON Schemas for
these messages are in `schemas/`; `tools/conform.py` checks files against them.

## 1. Ingest records (`perfsage.ingest/0`)

UTF-8 NDJSON, one request per line. Files are `.ndjson`, `.ndjson.gz` or `.ndjson.zst`. Integers are
JSON integers (no fraction or exponent) within the signed 64-bit range.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `t` | integer ≥ 0 | yes | Request **start**, Unix epoch milliseconds |
| `e` | integer ≥ 0 | yes | Elapsed time in milliseconds |
| `l` | non-empty string | yes | Label (request or transaction name) |
| `s` | boolean | yes | Success |
| `c` | string | no | Response code |
| `m` | string | no | Failure message |
| `b` | integer ≥ 0 | no | Bytes received |
| `sb` | integer ≥ 0 | no | Bytes sent |
| `u` | integer ≥ 0 | no | Active users at this moment, on this generator |
| `tid` | string | no | Thread or virtual-user id |
| `g` | string | no | Load generator id |
| `lat` | integer ≥ 0 | no | Time to first byte, milliseconds |
| `con` | integer ≥ 0 | no | Connect time, milliseconds |

The first line of a file may be a header object: `{"schema": "perfsage.ingest/0", "run": <Run Context v1>}`.
A line with a `schema` key is a header, never a request.

A live-run frame body (section 2) is the same NDJSON with **no header line**: ingest records only.
The run's Run Context is posted once, to `POST /api/live/runs`. `conform.py --frame ingest` checks
frame bodies.

## 2. Live runs (served by Reveal)

All requests use `Authorization: Bearer <token>` with the `ingest` scope when authentication is on.

| Request | Body | Response |
|---|---|---|
| `POST /api/live/runs` | Run Context v1 (`run_id` required) | `201 {"id": "..."}`; the same `run_id` returns the same `id` with `200` |
| `POST /api/live/runs/{id}/frames?seq=N` | Ingest records, no header line; `Content-Encoding: gzip`, `zstd` or none | `200 {"ack": N, "abort": false, "reason": null}` |
| `POST /api/live/runs/{id}/finish` | empty | `200 {"report_id": "..."}`; repeatable |
| `GET /api/live/runs` | | Runs in progress |
| `GET /api/live/runs/{id}` | | Current snapshot |
| `GET /api/live/runs/{id}/events` | | Server-sent events, one snapshot per event |

- `seq` starts at 0 per producer and increases by 1. `producer` (query, default `0`) separates injectors sharing a run; each keeps its own sequence.
- A repeated `seq` is acknowledged and ignored, so producers may retry.
- `429` with `Retry-After` means: keep the frame and send it later.
- `abort: true` asks the producer to stop the test; it may ignore it.
- Producers only make outbound requests.

## 3. SignalPilot load-test mode (served by `signalpilot ui`)

| Request | Body | Response |
|---|---|---|
| `POST /api/loadtest/runs` | Run Context v1 (`run_id`, `sut.k8s.namespace` required) | `201 {"run_id": "..."}` |
| `POST /api/loadtest/runs/{run_id}/end` | `{"end": "RFC3339"}` or empty | `202 {"run_id": "...", "analysis_id": "..."}` |
| `GET /api/loadtest/runs/{run_id}` | | `{"run_id", "state": "running|analysing|done|failed", "analysis_id", "error"}` |

## 4. Server analysis on a Reveal report

`POST /api/reports/{id}/server` with a `perfsage.signalpilot.analysis/1.0` envelope (`write` scope).
`GET /api/reports/{id}/server` returns it. Reveal fills empty release and testbed fields from it and
records `field_sources[...] = "signalpilot"`.

## 5. Project file (`perfsage.yaml`)

See `schemas/`. SLOs, version probe, Reveal URL, SignalPilot target and notification channels.
Secrets are never written in the file; it names environment variables.

## 6. MCP servers

| Server | Command |
|---|---|
| JMeter MCP | `uvx perfsage-jmeter-mcp` |
| SignalPilot MCP | `signalpilot mcp` |
| Reveal MCP | `reveal mcp` (local data) or `reveal mcp --url URL --token TOKEN` |
