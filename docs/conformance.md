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
uv run perfsage-spec/tools/conform.py --frame ingest captured-frame-body.ndjson
uv run perfsage-spec/tools/conform.py --spec-dir vendor/perfsage-spec loadtest-status status.json
```

Without `uv`: `pip install 'jsonschema[format]>=4.18' 'pyyaml>=6.0.1' 'zstandard>=0.22'`, then `python tools/conform.py ...`.

| Contract key | Id | File it checks |
|---|---|---|
| `run-context` | `perfsage.run-context/1.0` | Run Context JSON |
| `perfsage-yaml` | `perfsage.perfsage-yaml/0.1` | `perfsage.yaml` (YAML or JSON) |
| `signalpilot-analysis` | `perfsage.signalpilot.analysis/1.0` | `signalpilot analyze --format json` stdout |
| `ingest` | `perfsage.ingest/0` | `.ndjson`, `.ndjson.gz` or `.ndjson.zst` results file; with `--frame`, one live-run frame body (records only, no header) |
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

Beyond the JSON Schema, with `date-time` format assertion turned on and only true integers counting as `integer` (`12.0` is a number, not an integer; JSON Schema validators accept it by default):

| Rule (`[keyword]` in the output) | Applies to |
|---|---|
| `file-extension`: `.ndjson`, `.ndjson.gz` or `.ndjson.zst`; compression matches the suffix | ingest |
| `compression`: the gzip or zstd stream decodes completely | ingest |
| `encoding`: strict UTF-8, no byte-order mark | all |
| `json`: every document (every line, for ingest) is one JSON value, nested no deeper than Python's recursion limit allows | all |
| `duplicate-key`: no object repeats a key (JSON objects and YAML mappings) | all |
| `non-finite`: no `NaN`, `Infinity` or `-Infinity` (including YAML `.nan` and `.inf`), and no number that overflows a 64-bit float, such as `1e400` | all |
| `surrogate`: no string or key with an escaped unpaired surrogate such as `"\udc80"` | all |
| `blank-line`: no empty lines; the last line may or may not end in a newline, and CRLF is accepted | ingest |
| `header-position`: a line with a `schema` key appears only as line 1 | ingest |
| `frame-header`: with `--frame`, no line has a `schema` key; frames carry records only | ingest with `--frame` |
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

At most 100 problems are listed per file; the rest are counted on one last line, `FAIL out/bad.ndjson: +N more problems`.

Exit status `0` when every file conforms (warnings do not fail), `1` when at least one does not, `2` for a usage or I/O error such as an unknown contract key, a missing file or `--frame` with a contract other than `ingest`.

Ingest files are streamed line by line, gzip and zstd included, so memory does not grow with the file. Measured on an Apple M1 with Python 3.13: 1 000 000 valid records (71 MB uncompressed) took 11 s with a 35 MB peak resident set; the gzip (5 MB) and zstd (4 MB) copies of the same file took 17 to 18 s with 35 to 38 MB. Lines that fail go through the full JSON Schema validator for exact messages and are slower.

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

Inside a test suite you may prefer to call a validator directly. Apply the same schema with format assertion on and the strict integer type, and reject non-finite numbers yourself; the other rules in the table above (duplicate keys, surrogates, window order, NDJSON framing) are then yours to cover.

```python
import json
from pathlib import Path

from jsonschema import Draft202012Validator, validators

SPEC = Path("perfsage-spec")
# 12.0 is not an integer in any PerfSage contract; JSON Schema's default type checker accepts it.
StrictValidator = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine(
        "integer", lambda _, value: isinstance(value, int) and not isinstance(value, bool)
    ),
)


def reject_non_finite(token: str) -> float:
    raise ValueError(f"{token} is not a finite JSON number")


def assert_conforms(text: str, schema_path: str) -> None:
    """Check a produced JSON document; needs ``jsonschema[format]``."""
    document = json.loads(text, parse_constant=reject_non_finite)
    schema = json.loads((SPEC / schema_path).read_text(encoding="utf-8"))
    validator = StrictValidator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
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

### Where the languages differ

Measured with the round-trip suites and probes against the generated types in 0.1.0:

| Input | Rust (serde_json) | Python (pydantic) | Java (`PerfsageJson.newMapper()`) |
|---|---|---|---|
| Duplicate key in an object | rejected for a field the struct defines; accepted (last wins) for unknown properties, and for every key inside `IngestLine` and the other unions, which parse through `serde_json::Value` | accepted (last wins) | rejected |
| `12.0` or `12.7` for an integer | rejected | rejected | rejected |
| Integer from 2^63 to 2^64 − 1 (outside the schema's range) | accepted by `u64` fields (those with `minimum >= 0`), rejected by `i64` fields | rejected | rejected |
| Integer above 2^64 − 1 | rejected | rejected | rejected |
| Escaped unpaired surrogate in a string value | rejected | rejected | rejected |
| Escaped unpaired surrogate in a key or inside an unknown property | rejected | rejected | accepted |

Which duplicate value a reader keeps is not part of the contract: producers must never write duplicates, and `conform.py` rejects them.

Use the generated `PerfsageJson.newMapper()` in Java. A plain `new ObjectMapper()` reads `{"ack": 12.7}` as `12`, accepts duplicate keys (the last wins), and without `Jdk8Module` drops a `null` `window.end` when it writes the object back, turning "still running" into "absent".

In Rust, `IngestLine` decides header or record by parsing each line into a `serde_json::Value` first and then into the chosen struct: two passes per line. That is fine for tools and tests. A hot ingest path such as Reveal's should parse records directly into `IngestRecord` and treat only line 1 as a possible header.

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
