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
- **Timestamps** are RFC 3339 with an offset. The schemas enforce this with a `pattern`, so it holds even where `format` is not asserted. `window.end` must not precede `window.start`.
- **`load_profile.declared_model` is declared, never inferred.** Absent means `unknown`.
- **SLOs live only in `perfsage.yaml`.** `window` defaults to `steady-state`; validators do not fill in defaults, so consumers must. `percentile_method` is required for `p50`, `p90`, `p95` and `p99`.
- **`perfsage.yaml` never contains webhook URLs.** `url_env` names the environment variable that holds the URL.
- **`field_sources`** values are `probe`, `ci`, `signalpilot`, `manual`, `flag` or `derived` (computed from the results file).

## Versioning

- A contract id ends in `<major>.<minor>`.
- **Minor versions are additive only:** new optional properties. Existing properties are never removed, renamed, retyped, made required or given a new meaning.
- **Consumers ignore unknown fields** and accept any later minor of a major they support. The 1.x schemas accept `…/1.<n>` in `schema` for this reason; producers write the exact version they implement.
- **A breaking change means a new major id** and a new schema file. Adding a value to a closed `enum`, or a new evidence `type`, is breaking. `signal.source` and `signal.kind` are open strings, so new collectors and signals are not.
- `perfsage.yaml` is `0.x`: `version` must be exactly `0.1`, and a later `0.x` may break it. Each version gets its own schema file.

## Validating in a product's CI

Pin this repository to a commit (a checkout or a vendored copy of `schemas/` and `examples/`), then:

1. **Producers:** generate a document from the real code path and validate it against the schema.
2. **Consumers:** parse every file under `examples/<contract>/valid/`, and check that unknown properties survive a round trip.
3. **Consumers:** fail loudly on a document with an unsupported major or a missing required field.

```python
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SPEC = Path("perfsage-spec")


def assert_conforms(document: dict[str, object], schema_path: str) -> None:
    schema = json.loads((SPEC / schema_path).read_text(encoding="utf-8"))
    errors = [f"{e.json_path}: {e.message}" for e in Draft202012Validator(schema).iter_errors(document)]
    assert not errors, f"document does not conform to {schema_path}: {errors}"
```

Rust (`jsonschema` crate) and Java (`networknt/json-schema-validator`) can load the same files. For `perfsage.yaml`, parse the YAML and validate the resulting object.

## Developing

```bash
uv run --python 3.12 --with jsonschema --with pyyaml --with pytest pytest -q
```

or `make test`. Every schema change starts with a fixture: see [examples/README.md](examples/README.md).

## License

[MIT](LICENSE)
