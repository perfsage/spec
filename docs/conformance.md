# Conformance guide

How a product proves that what it writes and reads matches these contracts. Spec version 0.1.0.

## What conforming means

A **producer** conforms when every document it emits, taken from the real code path rather than a hand-written sample, passes `tools/conform.py` for its contract.

A **consumer** conforms when it:

1. accepts every file under `examples/<contract>/valid/`;
2. keeps the `x_` keys in `valid/unknown-keys.*` when it stores, rewrites or forwards the document;
3. rejects every file under `examples/<contract>/invalid/` that it parses, and says which field is wrong. A consumer that only uses part of a contract may skip the fixtures for the parts it does not read, but must not silently accept them as something else;
4. fails loudly on a major version it does not support, and accepts any later minor of one it does.

## The checker

`tools/conform.py` is a single file with its dependencies declared inline ([PEP 723](https://peps.python.org/pep-0723/)), so `uv run` needs no setup. It runs on Python 3.10 or later.

```bash
uv run perfsage-spec/tools/conform.py --list
uv run perfsage-spec/tools/conform.py ingest out/results.ndjson.zst
uv run perfsage-spec/tools/conform.py run-context out/run-context.json
uv run perfsage-spec/tools/conform.py --spec-dir vendor/perfsage-spec loadtest-status status.json
```

Without `uv`: `pip install 'jsonschema[format]>=4.18' 'pyyaml>=6.0' 'zstandard>=0.22'`, then `python tools/conform.py ...`.

| Contract key | Id | File it checks |
|---|---|---|
| `run-context` | `perfsage.run-context/1.0` | Run Context JSON |
| `perfsage-yaml` | `perfsage.perfsage-yaml/0.1` | `perfsage.yaml` (YAML or JSON) |
| `signalpilot-analysis` | `perfsage.signalpilot.analysis/1.0` | `signalpilot analyze --format json` stdout |
| `ingest` | `perfsage.ingest/0` | `.ndjson`, `.ndjson.gz` or `.ndjson.zst` results file, or one live-run frame body |
| `live-run-created` | `perfsage.live.run-created/0` | Response to `POST /api/live/runs` |
| `live-frame-ack` | `perfsage.live.frame-ack/0` | Response to `POST /api/live/runs/{id}/frames` |
| `live-run-finished` | `perfsage.live.run-finished/0` | Response to `POST /api/live/runs/{id}/finish` |
| `loadtest-start` | `perfsage.loadtest.start/0` | Body of `POST /api/loadtest/runs` |
| `loadtest-end` | `perfsage.loadtest.end/0` | Body of `POST /api/loadtest/runs/{run_id}/end` (an empty file is an empty body) |
| `loadtest-started` | `perfsage.loadtest.started/0` | Response to `POST /api/loadtest/runs` |
| `loadtest-ended` | `perfsage.loadtest.ended/0` | Response to `POST /api/loadtest/runs/{run_id}/end` |
| `loadtest-status` | `perfsage.loadtest.status/0` | Response to `GET /api/loadtest/runs/{run_id}` |

Wire protocols v0 ([protocols.md](protocols.md)) also lists `GET /api/live/runs`, `GET /api/live/runs/{id}` and `GET /api/live/runs/{id}/events`. Their bodies are not specified yet, so there is no contract to check them against.

### What it checks

Beyond the JSON Schema, with `date-time` format assertion turned on:

| Rule (`[keyword]` in the output) | Applies to |
|---|---|
| `file-extension`: `.ndjson`, `.ndjson.gz` or `.ndjson.zst`; compression matches the suffix | ingest |
| `compression`: the gzip or zstd stream decodes completely | ingest |
| `encoding`: strict UTF-8, no byte-order mark | all |
| `json`: every document (every line, for ingest) is one JSON value | all |
| `duplicate-key`: no object repeats a key | all |
| `non-finite`: no `NaN`, `Infinity` or `-Infinity`, including YAML `.nan` and `.inf` | all |
| `blank-line`: no empty lines; the last line may or may not end in a newline, and CRLF is accepted | ingest |
| `header-position`: a line with a `schema` key appears only as line 1 | ingest |
| `window-order`: `window.end` is not before `window.start`, compared as instants (offsets applied) | Run Context, wherever it appears |
| `no-records` (warning): the file holds no request lines | ingest |
| `unknown-key` (warning): a key the contract does not define | perfsage.yaml |

### Output and exit status

One line per file, or per problem:

```text
ok out/results.ndjson.zst [ingest]
FAIL out/bad.ndjson: line 3: $.e: -4 is less than the minimum of 0 [minimum]
warn perfsage.yaml: $.slo: 'slo' is not defined by the contract; check for a typo [unknown-key]
```

Exit status `0` when every file conforms (warnings do not fail), `1` when at least one does not, `2` for a usage or I/O error such as an unknown contract key or a missing file.

## Running it in CI

Pin the spec to a tag. Do not follow `main`.

**GitHub Actions**

```yaml
- uses: actions/checkout@v4
  with:
    repository: perfsage/spec
    ref: v0.1.0
    path: perfsage-spec
- uses: astral-sh/setup-uv@v5
- name: Produce output from the real code path
  run: ./scripts/produce-sample-output.sh out/
- name: Check it against the PerfSage contracts
  run: uv run perfsage-spec/tools/conform.py ingest out/*.ndjson*
```

**GitLab CI**

```yaml
conformance:
  image: ghcr.io/astral-sh/uv:python3.12-bookworm-slim
  script:
    - apt-get update && apt-get install -y --no-install-recommends git
    - git clone --depth 1 --branch v0.1.0 https://github.com/perfsage/spec perfsage-spec
    - ./scripts/produce-sample-output.sh out/
    - uv run perfsage-spec/tools/conform.py ingest out/*.ndjson*
```

`produce-sample-output.sh` stands for whatever your repository already uses to run the product on a small input.

**Consumers** check the other direction: loop over the fixtures in a unit test.

```python
from pathlib import Path

import pytest

SPEC = Path("perfsage-spec")


@pytest.mark.parametrize("path", sorted((SPEC / "examples/ingest/valid").iterdir()), ids=lambda p: p.name)
def test_reads_every_valid_ingest_fixture(path: Path) -> None:
    run = my_product.read_ingest(path)  # your reader
    assert run.request_count > 0
```

### Validating without the checker

Inside a test suite you may prefer to call a validator directly. Apply the same schema with format assertion on, and reject non-finite numbers yourself; the extra rules in the table above (duplicate keys, window order, NDJSON framing) are then yours to cover.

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

## Using the generated types

Generated from the schemas by `make generate`; do not edit them. They check **shape**: required fields, JSON types, closed enums and consts, union tags. They do **not** check value rules (`minimum`, `minLength`, `pattern`, `format`, `window-order`); run the schema or `conform.py` for those. `types/rejected-fixtures.json` lists the invalid fixtures that every language's types reject; the others are value errors that only the schema catches.

| Language | Install | Notes |
|---|---|---|
| Rust | `perfsage-spec = { git = "https://github.com/perfsage/spec", tag = "v0.1.0" }` | serde, Rust 1.74 or later. Optional is `Option<T>`; optional and nullable is `Option<Option<T>>` (`None` absent, `Some(None)` null). |
| Python | `pip install "perfsage-spec @ git+https://github.com/perfsage/spec@v0.1.0#subdirectory=types/python"` | pydantic 2.7 or later, Python 3.10 or later. Strict models. Write with `to_wire()` or `to_json()`, which keep wire names and omit unset fields. |
| Java | `git clone --branch v0.1.0 https://github.com/perfsage/spec && mvn -f spec/types/java/pom.xml install`, then depend on `com.perfsage:perfsage-spec:0.1.0` | Jackson 2.18, Java 17. Read and write with `PerfsageJson.newMapper()`, which turns off scalar coercion and rejects duplicate keys. Absent is Java `null`; optional and nullable is `Optional<T>` (`Optional.empty()` is JSON null). |

Nothing is published to crates.io, PyPI or Maven Central in 0.1.0.

Unknown keys are kept in every language: `extra` (Rust), pydantic extras (Python), `getExtra()` (Java).

| Contract | Rust (`perfsage_spec::`) | Python (`perfsage_spec.`) | Java (`com.perfsage.spec.`) |
|---|---|---|---|
| `run-context` | `run_context::RunContext` | `run_context.RunContext` | `runcontext.RunContext` |
| `perfsage-yaml` | `perfsage_yaml::PerfsageYaml` | `perfsage_yaml.PerfsageYaml` | `perfsageyaml.PerfsageYaml` |
| `signalpilot-analysis` | `signalpilot_analysis::SignalPilotAnalysis` | `signalpilot_analysis.SignalPilotAnalysis` | `signalpilotanalysis.SignalPilotAnalysis` |
| `ingest` (one line) | `ingest::IngestLine` (enum of `IngestHeader`, `IngestRecord`) | `ingest.IngestLine` (annotated union; use a `TypeAdapter`) | `ingest.IngestLine` (interface; `IngestHeader`, `IngestRecord`) |
| `live-run-created` | `live::RunCreated` | `live.RunCreated` | `live.RunCreated` |
| `live-frame-ack` | `live::FrameAck` | `live.FrameAck` | `live.FrameAck` |
| `live-run-finished` | `live::RunFinished` | `live.RunFinished` | `live.RunFinished` |
| `loadtest-start` | `loadtest::StartRequest` (alias of `RunContext`) | `loadtest.StartRequest` (alias of `RunContext`) | `runcontext.RunContext` |
| `loadtest-end` | `loadtest::EndRequest` | `loadtest.EndRequest` | `loadtest.EndRequest` |
| `loadtest-started` | `loadtest::RunStarted` | `loadtest.RunStarted` | `loadtest.RunStarted` |
| `loadtest-ended` | `loadtest::RunEnded` | `loadtest.RunEnded` | `loadtest.RunEnded` |
| `loadtest-status` | `loadtest::RunStatus` | `loadtest.RunStatus` | `loadtest.RunStatus` |

`loadtest-start` requires `sut.k8s.namespace`, which Run Context leaves optional; the types cannot express that, so check it (or run the schema) before calling SignalPilot. An empty `loadtest-end` body has no type; treat it as an `EndRequest` with no `end`.

### Reading an ingest file

The types read one line. Framing (decompression, splitting, the header-first rule) is the reader's job:

```python
import json

from pydantic import TypeAdapter

from perfsage_spec.ingest import IngestHeader, IngestLine, IngestRecord

LINE = TypeAdapter(IngestLine)

with open("results.ndjson", encoding="utf-8") as handle:
    for number, text in enumerate(handle, start=1):
        line = LINE.validate_json(text)
        if isinstance(line, IngestHeader) and number != 1:
            raise ValueError(f"line {number}: a header may only be the first line")
        if isinstance(line, IngestRecord):
            ...
```

```rust
use perfsage_spec::ingest::IngestLine;

for (index, text) in contents.lines().enumerate() {
    match serde_json::from_str::<IngestLine>(text)? {
        IngestLine::IngestHeader(header) if index == 0 => { /* run context in header.run */ }
        IngestLine::IngestHeader(_) => return Err(format!("line {}: header after line 1", index + 1).into()),
        IngestLine::IngestRecord(record) => { /* record.t, record.e, record.l, record.s */ }
    }
}
```

## Producer notes per contract

- **Ingest.** `t` is the request **start** in Unix epoch milliseconds. Tools that log completion time must subtract the elapsed time before writing `t`; document which your tool does and test it on a real run. Write `g` when more than one generator writes to the same run, and write `u` per generator, not summed.
- **Run Context.** Leave unset fields out; `null` only for `window.end` and the numeric `load_profile` fields. Record where each derived value came from in `field_sources`. `load_profile.declared_model` comes from configuration, never from observed behaviour.
- **perfsage.yaml.** CLIs that read it should print the `unknown-key` warnings that `conform.py` reports; a typo such as `slo:` is otherwise a valid file with no SLOs.
- **Live and load-test responses.** Servers check their response bodies with `conform.py` in an integration test that drives the real HTTP handler.
