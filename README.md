# perfsage-spec

Shared contracts for the PerfSage open-source performance-engineering tools. The products do not share a library. They share versioned JSON Schemas (draft 2020-12) and example fixtures that each product's CI validates against.

## Contracts

| Contract | Id | Schema | What it is for | Produced by | Consumed by |
|---|---|---|---|---|---|
| Run Context | `perfsage.run-context/1.0` | `schemas/run-context/1.0.schema.json` | Identity of one load-test run: project, release, environment, testbed, load profile, time window | Reveal CLI and Listener | Reveal server, SignalPilot |
| Project file | `perfsage.perfsage-yaml/0.1` | `schemas/perfsage-yaml/0.1.schema.json` | `perfsage.yaml` in the application repo: scenarios, environments, SLOs, integrations | The user | Reveal, SignalPilot, SLO Reporter, JMeter MCP |
| SignalPilot analysis | `perfsage.signalpilot.analysis/1.0` | `schemas/signalpilot-analysis/1.0.schema.json` | `signalpilot analyze --format json` on stdout | SignalPilot 1.1 and later | JMeter MCP 0.3 and later, Reveal |

The table shows the intended roles. [docs/compatibility.md](docs/compatibility.md) records what is built today.

## Rules the schemas cannot express

- **Unknown properties are allowed everywhere.** Consumers ignore them, and preserve them when they store, rewrite or forward a document. Typed models must keep extra fields (`serde(flatten)`, pydantic `extra="allow"`, Jackson `@JsonAnySetter`).
- **Omit, do not null.** In Run Context, leave unset fields out. `null` is valid only for `window.end` and the numeric `load_profile` fields.
- **Timestamps** are RFC 3339 with an offset. A `pattern` enforces the shape everywhere; only `format` assertion rejects impossible dates such as `2026-02-30`, so enable it. `window.end` must not precede `window.start`.
- **Numbers are finite.** `NaN` and `Infinity` are not JSON and are invalid in every contract. pydantic's `model_dump(mode="json")` keeps them as floats and `json.dumps` writes them out, so producers must remove or replace them and should serialise with `allow_nan=False`.
- **`load_profile.declared_model` is declared, never inferred.** Absent means `unknown`.
- **SLOs live only in `perfsage.yaml`.** `window` defaults to `steady-state`; validators do not fill in defaults, so consumers must. `percentile_method` is required for `p50`, `p90`, `p95` and `p99`.
- **`perfsage.yaml` never contains webhook URLs.** `url_env` names the environment variable that holds the URL.
- **Warn on unknown keys in `perfsage.yaml`.** The schemas stay open by design, so a typo passes validation: `slo:` instead of `slos:` is a valid file that defines no SLOs. Producers and CLIs should warn on every key they do not recognise.
- **`field_sources`** values are `probe`, `ci`, `signalpilot`, `manual`, `flag` or `derived` (computed from the results file).

## Versioning

- A contract id ends in `<major>.<minor>`.
- **Minor versions are additive only:** new optional properties. Existing properties are never removed, renamed, retyped, made required or given a new meaning.
- **Consumers ignore unknown fields** and accept any later minor of a major they support. The 1.x schemas accept `…/1.<n>` in `schema` for this reason; producers write the exact version they implement.
- **A breaking change means a new major id** and a new schema file. Adding a value to a closed `enum`, or a new evidence `type`, is breaking. `signal.source` and `signal.kind` are open strings, so new collectors and signals are not.
- `perfsage.yaml` is `0.x`: `version` must be exactly `0.1`, and a later `0.x` may break it. Each version gets its own schema file.
- Only `0.1` may be written as a number (`version: 0.1` or `version: "0.1"`). Later versions must be quoted strings, because YAML reads `0.10` as the number `0.1`.

## Validating in a product's CI

Pin this repository to a commit (a checkout or a vendored copy of `schemas/` and `examples/`), then:

1. **Producers:** generate a document from the real code path and validate it against the schema.
2. **Consumers:** parse every file under `examples/<contract>/valid/`, and check that the `x_` keys in `unknown-keys.*` survive a round trip.
3. **Consumers:** fail loudly on a document with an unsupported major or a missing required field.

```python
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SPEC = Path("perfsage-spec")


def reject_non_finite(token: str) -> float:
    raise ValueError(f"{token} is not a finite JSON number")


def assert_conforms(text: str, schema_path: str) -> None:
    """Check a produced JSON document; needs ``jsonschema[format]``."""
    document = json.loads(text, parse_constant=reject_non_finite)
    schema = json.loads((SPEC / schema_path).read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    errors = [f"{e.json_path}: {e.message}" for e in validator.iter_errors(document)]
    assert not errors, f"document does not conform to {schema_path}: {errors}"
```

Without the `format` extra the `date-time` check is silently skipped. Rust (`jsonschema` crate) and Java (`networknt/json-schema-validator`) can load the same files; turn format assertion on there too. For `perfsage.yaml`, parse the YAML and validate the resulting object.

## Developing

```bash
uv run --python 3.12 --with 'jsonschema[format]' --with pyyaml --with pytest pytest -q
```

or `make test`. Every schema change starts with a fixture: see [examples/README.md](examples/README.md).

## License

[MIT](LICENSE)
