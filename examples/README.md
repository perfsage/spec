# Fixtures

`<contract>/valid/` documents must pass the schema. `<contract>/invalid/` documents are each wrong for exactly one reason; `tests/test_schemas.py` asserts the failing path, keyword and, for `required`, the missing property. `valid/unknown-keys.*` carry `x_` keys that consumers must preserve. Add a new invalid fixture to the `INVALID` table in that file.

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
