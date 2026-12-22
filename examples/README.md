# Fixtures

`<contract>/valid/` documents must pass the schema. `<contract>/invalid/` documents are each wrong for exactly one reason; `tests/test_schemas.py` runs them through `tools/conform.py` and asserts the failing path, keyword and, for `required`, the missing property. Keywords such as `window-order` or `blank-line` are rules the checker adds to the schema. `valid/unknown-keys.*` carry `x_` keys that consumers must preserve. Add a new invalid fixture to the `INVALID` table in that file.

## run-context

| Invalid fixture | Reason |
|---|---|
| `missing-run-id.json` | `run_id` is required |
| `major-version-2.json` | A different major version is a different contract |
| `bad-testbed-fingerprint.json` | Fingerprint is not `sha256:` plus 64 hex digits |
| `window-without-start.json` | `window` needs `start` |
| `timestamp-without-offset.json` | Timestamp has no UTC offset |
| `impossible-date.json` | 30 February does not exist (needs format assertion) |
| `unknown-field-source.json` | `field_sources` value is outside the enum |
| `window-end-before-start.json` | `window.end` precedes `window.start` |

## perfsage-yaml

Each valid case exists as YAML and as the equivalent JSON.

| Invalid fixture | Reason |
|---|---|
| `unsupported-version.yaml` | Only version `0.1` is defined |
| `percentile-without-method.yaml` | A percentile SLO needs `percentile_method` |
| `unknown-slo-metric.yaml` | `avg` is not an SLO metric |
| `notify-url-in-url-env.yaml` | `url_env` holds a URL instead of a variable name |
| `notify-inline-url.yaml` | A notify target carries a literal `url` |

## signalpilot-analysis

| Invalid fixture | Reason |
|---|---|
| `confidence-above-one.json` | `confidence` is 0 to 1 |
| `unknown-evidence-type.json` | Evidence is `signal`, `log_cluster` or `git_change` |
| `unknown-coverage-status.json` | Status is `ok`, `partial`, `skipped` or `failed` |
| `missing-degraded.json` | `degraded` is required |
| `window-without-baseline.json` | A window needs all four bounds and `step_s` |
| `malformed-log-cluster.json` | A log cluster needs `template` |

## ingest

Files are NDJSON. `full.ndjson` carries a header with a full Run Context and every record field; `crlf-line-endings.ndjson` and `no-final-newline.ndjson` cover framing that readers must accept. `tests/test_conform.py` covers `.ndjson.gz` and `.ndjson.zst` by compressing these fixtures.

| Invalid fixture | Reason |
|---|---|
| `missing-success.ndjson` | A record needs `s` |
| `negative-elapsed.ndjson` | `e` is not negative |
| `empty-label.ndjson` | `l` is not empty |
| `fractional-start.ndjson` | `t` is integer milliseconds |
| `success-as-string.ndjson` | `s` is a boolean, not `"true"` |
| `unsupported-header-version.ndjson` | The header names a version other than `perfsage.ingest/0` |
| `header-run-without-run-id.ndjson` | The header's Run Context has no `run_id` |
| `header-window-end-before-start.ndjson` | The header's `window.end` precedes `window.start` |
| `header-not-first.ndjson` | A header after line 1 |
| `blank-line.ndjson` | An empty line between records |
| `not-json.ndjson` | A CSV line instead of JSON |
| `non-finite-elapsed.ndjson` | `NaN` is not JSON |
| `duplicate-key.ndjson` | `e` appears twice in one record |
| `integral-float-start.ndjson` | `t` is written as `1797948000000.0`; an integer has no fraction or exponent |
| `oversized-integer.ndjson` | `t` does not fit a signed 64-bit integer |
| `lone-surrogate.ndjson` | `m` contains the escape `\udc80`, an unpaired surrogate that is not Unicode text |

`invalid-frame/` holds files that are valid ingest files but not valid live-run frame bodies; `tests/test_schemas.py` checks them with `conform.py --frame` (table `INVALID_FRAME`). The valid fixtures without a header are also valid frames.

| Invalid frame | Reason |
|---|---|
| `header-first.ndjson` | A frame carries records only; the Run Context is posted once to `POST /api/live/runs` |

## live-run-created

| Invalid fixture | Reason |
|---|---|
| `missing-id.json` | `id` is required |
| `empty-id.json` | `id` is not empty |
| `numeric-id.json` | `id` is a string |

## live-frame-ack

| Invalid fixture | Reason |
|---|---|
| `missing-reason.json` | `reason` is required; it is `null` when there is none |
| `negative-ack.json` | `ack` is a sequence number, 0 or more |
| `fractional-ack.json` | `ack` is an integer |
| `abort-as-string.json` | `abort` is a boolean |

## live-run-finished

| Invalid fixture | Reason |
|---|---|
| `missing-report-id.json` | `report_id` is required |
| `empty-report-id.json` | `report_id` is not empty |
| `null-report-id.json` | `report_id` is a string, never `null` |

## loadtest-start

The body is a Run Context that also names the Kubernetes namespace under test.

| Invalid fixture | Reason |
|---|---|
| `missing-sut.json` | `sut` is required here |
| `missing-namespace.json` | `sut.k8s.namespace` is required here |
| `empty-namespace.json` | `sut.k8s.namespace` is not empty |
| `missing-run-id.json` | `run_id` is required |
| `window-end-before-start.json` | `window.end` precedes `window.start` |

## loadtest-end

`empty-body.json` is a zero-byte file: the request may have no body.

| Invalid fixture | Reason |
|---|---|
| `end-without-offset.json` | `end` has no UTC offset |
| `impossible-date.json` | 30 February does not exist (needs format assertion) |
| `epoch-end.json` | `end` is RFC 3339 text, not epoch milliseconds |
| `array-body.json` | The body is an object |

## loadtest-started

| Invalid fixture | Reason |
|---|---|
| `missing-run-id.json` | `run_id` is required |
| `empty-run-id.json` | `run_id` is not empty |
| `numeric-run-id.json` | `run_id` is a string |

## loadtest-ended

| Invalid fixture | Reason |
|---|---|
| `missing-analysis-id.json` | `analysis_id` is required |
| `null-analysis-id.json` | `analysis_id` is a string, never `null` |
| `empty-run-id.json` | `run_id` is not empty |

## loadtest-status

All four keys are always present; `analysis_id` and `error` are `null` when they do not apply.

| Invalid fixture | Reason |
|---|---|
| `unknown-state.json` | `state` is `running`, `analysing`, `done` or `failed` |
| `done-without-analysis-id.json` | A `done` run names its analysis |
| `failed-without-error.json` | A `failed` run says why |
| `missing-error.json` | `error` is required, even when `null` |
