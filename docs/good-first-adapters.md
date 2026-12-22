# Good first adapters

Ready-to-file issue texts for five converters from a load tool's output to `perfsage.ingest/0`. File each one in the Reveal repository (`perfsage/reveal`) with the labels `good first issue` and `integration`; the code lives in `integrations/<tool>/`, next to `integrations/locust/`.

Every issue shares the [common acceptance criteria](#common-acceptance-criteria) below; paste that section into each issue under its tool-specific criteria. What each text says about the tool's output format is labelled **verified** (checked by running the tool, with the version) or **to confirm** (from the tool's documentation or general knowledge, not checked here). The first task in every "to confirm" case is to attach a real, sanitised sample.

## Common acceptance criteria

- [ ] `integrations/<tool>/` holds the converter, a README (install, one command line, the mapping table, known limits), a sanitised sample of the tool's real output under `fixtures/`, and the expected `.ndjson`.
- [ ] Output is `perfsage.ingest/0` NDJSON as defined in [perfsage-spec v0.1.0](https://github.com/perfsage/spec/blob/v0.1.0/docs/protocols.md): `.ndjson`, or `.ndjson.zst` / `.ndjson.gz` when asked to compress.
- [ ] CI produces the output from the fixture and runs the spec's checker, which must exit 0:

  ```bash
  uv run perfsage-spec/tools/conform.py ingest out/<tool>.ndjson
  ```

  (spec pinned to tag `v0.1.0`; see the [conformance guide](conformance.md#running-it-in-ci)).
- [ ] `t` is the request **start** in Unix epoch milliseconds, `e` the elapsed milliseconds, both integers. A unit test pins at least one record's `t`, `e`, `l`, `s` to values worked out by hand from the fixture.
- [ ] The number of records equals the request count in the tool's own summary for the same run; the test asserts it.
- [ ] The first line is a header, `{"schema": "perfsage.ingest/0", "run": {...}}`, with `generator.tool` set to `"other"` (the 1.0 enum has no value for this tool; adding one is a breaking change) and `tags.generator_tool` set to the tool's name. `run_id` comes from `--run-id` or is a new ULID.
- [ ] `load_profile.declared_model` is written only from configuration the converter actually reads (a flag, a config file). It is never inferred from the results. Absent means unknown.
- [ ] Optional fields (`c`, `m`, `b`, `sb`, `u`, `tid`, `g`, `lat`, `con`) are written only when the tool measured them; nothing is estimated or back-filled. The README's mapping table says, for each field, where it comes from or that it is not available.
- [ ] Memory stays flat on large inputs: the converter streams, and a test converts a generated 1 000 000-request input (the README records the peak memory measured).

## 1. Vegeta adapter

**Title:** Ingest adapter for Vegeta results (`vegeta encode --to json`)

**Body:**

Convert Vegeta results into `perfsage.ingest/0` so a Vegeta attack can be analysed in Reveal.

Input: the JSON lines that `vegeta encode --to json` writes (one object per request), read from a file or stdin, so both of these work:

```bash
vegeta encode --to json results.bin | reveal-vegeta --run-id 01J... > vegeta.ndjson
echo "GET http://localhost:8080/" | vegeta attack -rate=50 -duration=30s | vegeta encode --to json | reveal-vegeta > vegeta.ndjson
```

Fields, **verified** with Vegeta 12.8.4 against a local HTTP server and a refused connection: `attack`, `seq`, `code`, `timestamp` (RFC 3339 with nanoseconds and the local offset), `latency` (integer nanoseconds), `bytes_out`, `bytes_in`, `error` (empty string on success), `body` (base64, or `null`), `method`, `url`, `headers`. A refused connection gives `code` 0 and the message in `error`.

| Ingest | From |
|---|---|
| `t` | `timestamp` converted to epoch milliseconds, floor. **To confirm** from Vegeta's source that `timestamp` is the send time, not the completion time, and link the line in the README |
| `e` | `latency` / 1 000 000, rounded to the nearest integer |
| `l` | `attack` when non-empty, else `method` + space + `url` without the query string (a `--label-query` flag keeps it) |
| `s` | `error` is empty and 200 ≤ `code` < 400, the rule Vegeta's own success ratio uses (**to confirm** in `vegeta report` docs; state it in the README) |
| `c` | `code` as a string; omitted when `code` is 0 |
| `m` | `error` when non-empty |
| `b`, `sb` | `bytes_in`, `bytes_out` |
| `tid` | not available |
| `u` | not available; Vegeta does not report concurrent workers per request |

`declared_model`: `"open"` only when the converter is given the attack's `-rate` (flag `--declared-rate`), since Vegeta's rate-based attack is an open model; otherwise leave it out.

Tool-specific criteria:

- [ ] The fixture contains at least one success, one HTTP error and one transport error (`code` 0).
- [ ] Ignores `body` and `headers`; never writes response bodies into the output.
- [ ] Handles a `timestamp` with any offset (the test includes `+05:30` and `Z`).

## 2. Artillery adapter

**Title:** Ingest adapter for Artillery (per-request records from an `afterResponse` hook)

**Body:**

Artillery's `--output` report holds aggregated counters and histograms, not one entry per request (**to confirm** against Artillery 2.x), so a converter from that file cannot produce `perfsage.ingest/0`. The adapter is instead an Artillery processor module that writes one record per HTTP response.

```yaml
config:
  processor: "./node_modules/reveal-artillery/index.js"
scenarios:
  - flow:
      - get:
          url: "/cart"
          afterResponse: "revealRecord"
```

Proposed mapping (**to confirm**: Artillery 2.x passes a `got` response whose `timings` object carries epoch-millisecond `start`, `response`, `end` and a `phases` object with `firstByte`, `tcp`, `total`):

| Ingest | From |
|---|---|
| `t` | `response.timings.start` |
| `e` | `response.timings.phases.total` |
| `l` | the request's `name` when set, else method + space + URL path |
| `s` | the status is below 400 and no error was raised; requests that fail before a response (an `error` event) are recorded with `s: false` and the error code in `m` |
| `c` | `response.statusCode` as a string |
| `lat` | `response.timings.phases.firstByte` |
| `con` | `response.timings.phases.tcp`, when present |
| `b` | body length in bytes |
| `tid` | the virtual user's id (`context.vars.$uuid`; **to confirm**) |
| `g` | worker id: hostname plus Artillery worker number, so distributed runs keep generators apart |

`declared_model`: `"open"` when every phase uses `arrivalRate` or `arrivalCount`, read from the script's `config.phases`; otherwise leave it out.

Tool-specific criteria:

- [ ] An example script under `integrations/artillery/example/` runs against a local server in CI (`npx artillery run`) and its output passes the checker.
- [ ] Records are appended to a file per worker without holding them in memory; the README says how to merge worker files.
- [ ] Requests that error before a response are recorded, and a test covers it.
- [ ] Works when other `afterResponse` hooks are present (chains rather than replaces).

## 3. wrk2 adapter

**Title:** Investigate and, if possible, build an ingest adapter for wrk2

**Body:**

wrk2 differs from the other tools here, so this issue starts with a short investigation and may end with a documented "not possible" instead of code.

What is known (**to confirm** against the wrk2 source, citing lines in the README):

- wrk2's Lua API has `request()`, `response(status, headers, body)` and `done(summary, latency, requests)`. `response()` receives no timing, and `done()` receives aggregated histograms, not individual requests.
- wrk2 measures latency from each request's **intended** send time under the constant rate (`-R`), which corrects coordinated omission. A per-request time measured in Lua would be service time, a different latency definition.

Tasks:

1. Confirm the points above. Check whether a small patch to wrk2 (or a maintained fork) could log the intended start and the corrected latency per request.
2. If per-request records are possible, build the converter with `t` = intended start, `e` = corrected latency, `tags.latency_definition` = `"corrected-from-intended-start"`, and the common criteria below.
3. If not, add `integrations/wrk2/README.md` explaining why wrk2 cannot produce `perfsage.ingest/0`, and close the issue. Do **not** fabricate per-request records from the histogram: Reveal treats every ingest line as a measured request.

`declared_model`: `"open"` is defensible only for the `-R` rate and only from the command line; leave it out otherwise.

Tool-specific criteria:

- [ ] The README cites the wrk2 source for every claim about what is and is not exposed.
- [ ] If code is built: the record count matches wrk2's request count, and a test shows the latency is the corrected one (a deliberately stalled server makes corrected latency exceed service time).

## 4. NeoLoad CSV adapter

**Title:** Ingest adapter for NeoLoad raw-data CSV exports

**Body:**

Convert a NeoLoad raw-data CSV export (one row per request or transaction) into `perfsage.ingest/0`.

Nothing about the format is verified here. Start by attaching a sanitised export from a real NeoLoad run (and the NeoLoad version) to this issue; the column names, separator, decimal mark, time zone and time unit all depend on the version and export settings and must be read from that file, not assumed.

Expected mapping, to be confirmed against the sample:

| Ingest | From (likely column) |
|---|---|
| `t` | request start time; convert from the export's time zone and unit to epoch milliseconds. If the export only gives offsets from the test start, the test start must come from a flag, and the README says so |
| `e` | response time, converted to milliseconds |
| `l` | element (request or transaction) name; keep the user path as a prefix when names repeat across user paths |
| `s` | success or failure column |
| `c` | HTTP status, when exported |
| `m` | error message or assertion text, when exported |
| `tid` | virtual-user id |
| `g` | load generator or zone, when exported |

Tool-specific criteria:

- [ ] The sample, its NeoLoad version and its export settings are recorded in `fixtures/README.md`.
- [ ] Handles `,` and `;` separators and a decimal comma, chosen by flag or by reading the header; a test covers each that the real export uses.
- [ ] Transaction rows and request rows are told apart; the README says which ones become records (`l` for a transaction is the transaction name).
- [ ] Rejects a file whose required columns are missing, naming the columns it found.

## 5. BlazeMeter export adapter

**Title:** Ingest adapter for BlazeMeter test artifacts (per-engine `kpi.jtl`)

**Body:**

BlazeMeter runs JMeter (through Taurus) on one or more engines. Each engine's downloadable artifacts include a `kpi.jtl` results file in JMeter CSV form (**to confirm** against a real download, and record the date: the artifact layout is BlazeMeter's to change). Convert a downloaded artifacts directory or zip, with one or more engines, into a single `perfsage.ingest/0` file.

```bash
reveal-blazemeter artifacts-engine-1.zip artifacts-engine-2.zip --run-id 01J... > blazemeter.ndjson.zst
```

Mapping from the JMeter CSV columns:

| Ingest | From |
|---|---|
| `t` | `timeStamp`. JMeter writes the start or the end time depending on `sampleresult.timestamp.start`; confirm which one the BlazeMeter engines use (compare a sample against `elapsed` and the run's start in the BlazeMeter report) and subtract `elapsed` if it is the end |
| `e` | `elapsed` |
| `l` | `label` |
| `s` | `success` |
| `c` | `responseCode` |
| `m` | `failureMessage`, when non-empty |
| `b`, `sb` | `bytes`, `sentBytes` |
| `u` | `allThreads` |
| `tid` | `threadName` |
| `lat`, `con` | `Latency`, `Connect` |
| `g` | the engine id from the artifact name or its metadata, so that `u` stays per engine |

The header's Run Context uses `generator.tool: "jmeter"` (the engines run JMeter) and `tags.generator_tool: "blazemeter"`; this replaces the common criterion's `"other"`.

Tool-specific criteria:

- [ ] Two engines in the fixture; the output interleaves them by `t` and keeps them apart with `g`.
- [ ] Column order is read from the CSV header, not assumed; a JTL without a header is rejected with a message naming the expected columns.
- [ ] Fetching artifacts through the BlazeMeter API is out of scope for this issue; the converter reads local files only, and never asks for or stores API keys.
