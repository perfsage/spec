"""Conformance tests for the PerfSage shared contracts."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import conform
import pytest
import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"

SCHEMAS: dict[str, tuple[str, str]] = {
    "run-context": ("schemas/run-context/1.0.schema.json", "perfsage.run-context/1.0"),
    "perfsage-yaml": ("schemas/perfsage-yaml/0.1.schema.json", "perfsage.perfsage-yaml/0.1"),
    "signalpilot-analysis": (
        "schemas/signalpilot-analysis/1.0.schema.json",
        "perfsage.signalpilot.analysis/1.0",
    ),
    "ingest": ("schemas/ingest/0.schema.json", "perfsage.ingest/0"),
    "live-run-created": ("schemas/live-run-created/0.schema.json", "perfsage.live.run-created/0"),
    "live-frame-ack": ("schemas/live-frame-ack/0.schema.json", "perfsage.live.frame-ack/0"),
    "live-run-finished": ("schemas/live-run-finished/0.schema.json", "perfsage.live.run-finished/0"),
    "loadtest-start": ("schemas/loadtest-start/0.schema.json", "perfsage.loadtest.start/0"),
    "loadtest-end": ("schemas/loadtest-end/0.schema.json", "perfsage.loadtest.end/0"),
    "loadtest-started": ("schemas/loadtest-started/0.schema.json", "perfsage.loadtest.started/0"),
    "loadtest-ended": ("schemas/loadtest-ended/0.schema.json", "perfsage.loadtest.ended/0"),
    "loadtest-status": ("schemas/loadtest-status/0.schema.json", "perfsage.loadtest.status/0"),
}

# Contracts whose schema embeds a copy of Run Context (schemas stay self-contained).
EMBEDS_RUN_CONTEXT = ["ingest", "loadtest-start"]

# Each invalid fixture is wrong for exactly one reason: the problems it must produce,
# as (location, failing keyword or rule, missing property for "required").
INVALID: dict[str, dict[str, set[tuple[str, str, str | None]]]] = {
    "run-context": {
        "missing-run-id.json": {("$", "required", "run_id")},
        "major-version-2.json": {("$.schema", "pattern", None)},
        "bad-testbed-fingerprint.json": {("$.environment.testbed_fingerprint", "pattern", None)},
        "window-without-start.json": {("$.window", "required", "start")},
        "timestamp-without-offset.json": {
            ("$.window.start", "pattern", None),
            ("$.window.start", "format", None),
        },
        "impossible-date.json": {("$.window.start", "format", None)},
        "unknown-field-source.json": {("$.field_sources['release.version']", "enum", None)},
        "window-end-before-start.json": {("$.window.end", "window-order", None)},
    },
    "perfsage-yaml": {
        "unsupported-version.yaml": {("$.version", "enum", None)},
        "percentile-without-method.yaml": {("$.slos[0]", "required", "percentile_method")},
        "unknown-slo-metric.yaml": {("$.slos[0].metric", "enum", None)},
        "notify-url-in-url-env.yaml": {("$.integrations.notify[0].url_env", "pattern", None)},
        "notify-inline-url.yaml": {("$.integrations.notify[0]", "not", None)},
    },
    "signalpilot-analysis": {
        "confidence-above-one.json": {("$.analysis.findings[0].confidence", "maximum", None)},
        "unknown-evidence-type.json": {("$.analysis.findings[0].evidence[0]", "oneOf", None)},
        "unknown-coverage-status.json": {("$.analysis.source_coverage[0].status", "enum", None)},
        "missing-degraded.json": {("$.analysis", "required", "degraded")},
        "window-without-baseline.json": {("$.analysis.window", "required", "baseline_start")},
        "malformed-log-cluster.json": {("$.analysis.log_clusters[0]", "required", "template")},
    },
    "ingest": {
        "missing-success.ndjson": {("line 1: $", "required", "s")},
        "negative-elapsed.ndjson": {("line 1: $.e", "minimum", None)},
        "empty-label.ndjson": {("line 1: $.l", "minLength", None)},
        "fractional-start.ndjson": {("line 1: $.t", "type", None)},
        "success-as-string.ndjson": {("line 1: $.s", "type", None)},
        "unsupported-header-version.ndjson": {("line 1: $.schema", "const", None)},
        "header-run-without-run-id.ndjson": {("line 1: $.run", "required", "run_id")},
        "header-window-end-before-start.ndjson": {("line 1: $.run.window.end", "window-order", None)},
        "header-not-first.ndjson": {("line 2", "header-position", None)},
        "blank-line.ndjson": {("line 2", "blank-line", None)},
        "not-json.ndjson": {("line 1", "json", None)},
        "non-finite-elapsed.ndjson": {("line 1: $.e", "non-finite", None)},
        "duplicate-key.ndjson": {("line 1", "duplicate-key", None)},
        "integral-float-start.ndjson": {("line 1: $.t", "type", None)},
        "oversized-integer.ndjson": {("line 1: $.t", "maximum", None)},
        "lone-surrogate.ndjson": {("line 1: $.m", "surrogate", None)},
    },
    "live-run-created": {
        "missing-id.json": {("$", "required", "id")},
        "empty-id.json": {("$.id", "minLength", None)},
        "numeric-id.json": {("$.id", "type", None)},
    },
    "live-frame-ack": {
        "missing-reason.json": {("$", "required", "reason")},
        "negative-ack.json": {("$.ack", "minimum", None)},
        "fractional-ack.json": {("$.ack", "type", None)},
        "abort-as-string.json": {("$.abort", "type", None)},
    },
    "live-run-finished": {
        "missing-report-id.json": {("$", "required", "report_id")},
        "empty-report-id.json": {("$.report_id", "minLength", None)},
        "null-report-id.json": {("$.report_id", "type", None)},
    },
    "loadtest-start": {
        "missing-sut.json": {("$", "required", "sut")},
        "missing-namespace.json": {("$.sut.k8s", "required", "namespace")},
        "empty-namespace.json": {("$.sut.k8s.namespace", "minLength", None)},
        "missing-run-id.json": {("$", "required", "run_id")},
        "window-end-before-start.json": {("$.window.end", "window-order", None)},
    },
    "loadtest-end": {
        "end-without-offset.json": {("$.end", "pattern", None), ("$.end", "format", None)},
        "impossible-date.json": {("$.end", "format", None)},
        "epoch-end.json": {("$.end", "type", None)},
        "array-body.json": {("$", "type", None)},
    },
    "loadtest-started": {
        "missing-run-id.json": {("$", "required", "run_id")},
        "empty-run-id.json": {("$.run_id", "minLength", None)},
        "numeric-run-id.json": {("$.run_id", "type", None)},
    },
    "loadtest-ended": {
        "missing-analysis-id.json": {("$", "required", "analysis_id")},
        "null-analysis-id.json": {("$.analysis_id", "type", None)},
        "empty-run-id.json": {("$.run_id", "minLength", None)},
    },
    "loadtest-status": {
        "unknown-state.json": {("$.state", "enum", None)},
        "done-without-analysis-id.json": {("$.analysis_id", "type", None)},
        "failed-without-error.json": {("$.error", "type", None)},
        "missing-error.json": {("$", "required", "error")},
    },
}


INVALID_FRAME: dict[str, set[tuple[str, str, str | None]]] = {
    "header-first.ndjson": {("line 1", "frame-header", None)},
}

INT64_MIN, INT64_MAX = -(2**63), 2**63 - 1


def load(path: Path) -> Any:
    """A fixture as plain data; an NDJSON file becomes the list of its lines."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".ndjson":
        return [json.loads(line) for line in text.splitlines()]
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def schema_for(contract: str) -> dict[str, Any]:
    schema: dict[str, Any] = load(ROOT / SCHEMAS[contract][0])
    return schema


def errors_for(contract: str, instance: Any) -> list[ValidationError]:
    validator = Draft202012Validator(schema_for(contract), format_checker=Draft202012Validator.FORMAT_CHECKER)
    return list(validator.iter_errors(instance))


def reason(error: ValidationError) -> tuple[str, str, str | None]:
    missing = error.message.split("'")[1] if error.validator == "required" else None
    return (error.json_path, str(error.validator), missing)


def x_keys(node: Any, depth: int = 0) -> list[tuple[int, str]]:
    """Every ``x_`` key in *node* with its nesting depth."""
    found: list[tuple[int, str]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key.startswith("x_"):
                found.append((depth, key))
            found.extend(x_keys(value, depth + 1))
    elif isinstance(node, list):
        for value in node:
            found.extend(x_keys(value, depth))
    return found


def fixtures(contract: str, kind: str) -> list[Path]:
    return sorted((EXAMPLES / contract / kind).iterdir())


def subschemas(schema: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every subschema that describes a value's shape, following local ``$ref``s.

    ``if`` and ``not`` only constrain, so they are skipped.
    """
    seen: set[str] = set()

    def walk(node: Any) -> Iterator[dict[str, Any]]:
        if not isinstance(node, dict):
            return
        yield node
        ref = node.get("$ref")
        if isinstance(ref, str) and ref not in seen:
            seen.add(ref)
            yield from walk(schema["$defs"][ref.removeprefix("#/$defs/")])
        for key in ("items", "additionalProperties", "then", "else"):
            yield from walk(node.get(key))
        for key in ("allOf", "oneOf", "anyOf", "prefixItems"):
            for member in node.get(key, []):
                yield from walk(member)
        for value in node.get("properties", {}).values():
            yield from walk(value)

    yield from walk(schema)


def is_object_schema(node: dict[str, Any]) -> bool:
    kind = node.get("type")
    return kind == "object" or (isinstance(kind, list) and "object" in kind)


def resolve(schema: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    ref = node.get("$ref")
    return schema["$defs"][ref.removeprefix("#/$defs/")] if isinstance(ref, str) else node


def has_optional_properties(schema: dict[str, Any]) -> bool:
    return any(
        is_object_schema(node) and set(node.get("properties", {})) - set(node.get("required", []))
        for node in subschemas(schema)
    )


def has_nested_objects(schema: dict[str, Any]) -> bool:
    return any(
        is_object_schema(node) and any(is_object_schema(resolve(schema, p)) for p in node.get("properties", {}).values())
        for node in subschemas(schema)
    )


VALID_CASES = [(c, p) for c in SCHEMAS for p in fixtures(c, "valid")]
INVALID_CASES = [(c, p) for c in SCHEMAS for p in fixtures(c, "invalid")]


def case_id(value: object) -> str:
    return value.name if isinstance(value, Path) else str(value)


def test_every_schema_and_fixture_directory_is_registered() -> None:
    schema_files = {p.relative_to(ROOT).as_posix() for p in (ROOT / "schemas").glob("*/*.schema.json")}
    assert schema_files == {path for path, _ in SCHEMAS.values()}
    assert {p.name for p in EXAMPLES.iterdir() if p.is_dir()} == set(SCHEMAS)
    assert {key: (c.schema, c.id) for key, c in conform.CONTRACTS.items()} == SCHEMAS


@pytest.mark.parametrize("contract", SCHEMAS)
def test_schema_is_valid_draft_2020_12(contract: str) -> None:
    schema = schema_for(contract)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == SCHEMAS[contract][1]
    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("contract", SCHEMAS)
def test_fixture_coverage(contract: str) -> None:
    valid_stems = {p.stem for p in fixtures(contract, "valid")}
    assert {"minimal", "unknown-keys"} <= valid_stems
    if has_optional_properties(schema_for(contract)):
        assert "full" in valid_stems
    assert {p.name for p in fixtures(contract, "invalid")} == set(INVALID[contract])
    assert len(INVALID[contract]) >= 3


@pytest.mark.parametrize(("contract", "path"), VALID_CASES, ids=case_id)
def test_valid_fixture_passes(contract: str, path: Path) -> None:
    report = conform.check_file(contract, path)
    assert [str(p) for p in report.errors] == []


@pytest.mark.parametrize(("contract", "path"), INVALID_CASES, ids=case_id)
def test_invalid_fixture_fails_for_its_documented_reason(contract: str, path: Path) -> None:
    report = conform.check_file(contract, path)
    assert {(p.location, p.keyword, p.missing) for p in report.errors} == INVALID[contract][path.name]


@pytest.mark.parametrize("stem", ["minimal", "full", "unknown-keys"])
def test_perfsage_yaml_and_json_fixtures_are_equivalent(stem: str) -> None:
    valid = EXAMPLES / "perfsage-yaml" / "valid"
    assert load(valid / f"{stem}.yaml") == load(valid / f"{stem}.json")


@pytest.mark.parametrize("contract", ["run-context", "signalpilot-analysis", "loadtest-start"])
def test_later_minor_versions_are_accepted(contract: str) -> None:
    document = load(EXAMPLES / contract / "valid" / "full.json")
    document["schema"] = document["schema"].replace("/1.0", "/1.7")
    document["added_in_1_7"] = {"kept": True}
    assert errors_for(contract, document) == []


def test_ingest_header_accepts_later_run_context_minors_but_only_ingest_0() -> None:
    header = load(EXAMPLES / "ingest" / "valid" / "full.ndjson")[0]
    header["run"]["schema"] = "perfsage.run-context/1.7"
    assert errors_for("ingest", header) == []
    for other in ["perfsage.ingest/0.1", "perfsage.ingest/1", "perfsage.ingest/0\n"]:
        header["schema"] = other
        assert [reason(e) for e in errors_for("ingest", header)] == [("$.schema", "const", None)]


def test_a_line_with_a_schema_key_is_a_header_never_a_record() -> None:
    record = {"t": 1797948000000, "e": 182, "l": "GET /cart", "s": True}
    assert [reason(e) for e in errors_for("ingest", {**record, "schema": None})] == [("$.schema", "const", None)]
    record_schema = schema_for("ingest")["$defs"]["record"]
    assert not Draft202012Validator(record_schema).is_valid({**record, "schema": "perfsage.ingest/0"})


@pytest.mark.parametrize("contract", SCHEMAS)
def test_unknown_properties_are_allowed_in_every_object(contract: str) -> None:
    closed: list[str] = []

    def walk(node: Any, where: str) -> None:
        if isinstance(node, dict):
            if node.get("additionalProperties") is False or "unevaluatedProperties" in node:
                closed.append(where)
            for key, value in node.items():
                walk(value, f"{where}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{where}/{index}")

    walk(schema_for(contract), "#")
    assert closed == []


@pytest.mark.parametrize("metric", ["p50", "p90", "p95", "p99"])
def test_every_percentile_metric_requires_a_method(metric: str) -> None:
    document = load(EXAMPLES / "perfsage-yaml" / "valid" / "minimal.yaml")
    document["slos"] = [
        {"name": "latency", "label": "*", "metric": metric, "threshold": 800, "comparison": "lte"}
    ]
    found = [reason(e) for e in errors_for("perfsage-yaml", document)]
    assert found == [("$.slos[0]", "required", "percentile_method")]


def test_load_profile_is_identical_in_run_context_and_project_file() -> None:
    run_context = copy.deepcopy(schema_for("run-context")["$defs"]["load_profile"])
    project = copy.deepcopy(schema_for("perfsage-yaml")["$defs"]["load_profile"])
    assert run_context == project


@pytest.mark.parametrize("contract", EMBEDS_RUN_CONTEXT)
def test_embedded_run_context_is_identical_to_run_context(contract: str) -> None:
    run_context = schema_for("run-context")
    embedding = schema_for(contract)
    body = {k: v for k, v in run_context.items() if k not in ("$schema", "$id", "$defs")}
    assert embedding["$defs"]["run_context"] == body
    for name, definition in run_context["$defs"].items():
        assert embedding["$defs"][name] == definition, name


def test_date_time_format_is_asserted() -> None:
    assert "date-time" in Draft202012Validator.FORMAT_CHECKER.checkers


@pytest.mark.parametrize("contract", SCHEMAS)
def test_anchored_patterns_reject_a_trailing_newline_without_format_assertion(contract: str) -> None:
    accepted: list[str] = []
    samples = {
        "date_time": "2026-12-22T14:00:00Z",
        "nullable_date_time": "2026-12-22T14:00:00Z",
        "/run_context/properties/schema": "perfsage.run-context/1.0",
        "/properties/schema": SCHEMAS[contract][1],
        "testbed_fingerprint": "sha256:" + "a" * 64,
        "url_env": "PERFSAGE_URL",
    }

    def walk(node: Any, where: str) -> None:
        if isinstance(node, dict):
            if str(node.get("pattern", "")).startswith("^"):
                sample = next(v for k, v in samples.items() if where.endswith(k))
                validator = Draft202012Validator(node)
                assert validator.is_valid(sample), where
                if validator.is_valid(sample + "\n"):
                    accepted.append(where)
            for key, value in node.items():
                walk(value, f"{where}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, f"{where}/{index}")

    walk(schema_for(contract), "#")
    assert accepted == []


@pytest.mark.parametrize("contract", SCHEMAS)
def test_unknown_keys_fixture_has_top_level_and_nested_unknown_keys(contract: str) -> None:
    path = next(p for p in fixtures(contract, "valid") if p.stem == "unknown-keys")
    found = x_keys(load(path))
    depths = {depth for depth, _ in found}
    assert 0 in depths
    if has_nested_objects(schema_for(contract)):
        assert max(depths) > 0
    schema_text = json.dumps(schema_for(contract))
    assert [key for _, key in found if f'"{key}"' in schema_text] == []


@pytest.mark.parametrize(
    ("field", "wrong"),
    [
        ("revision", 7),
        ("deploy_change", {"deployment": "checkout"}),
        ("log_clusters", [{}]),
        ("topology", {"nodes": [{}], "edges": []}),
        ("narrative", None),
        ("sources_used", "events"),
        ("sources_succeeded", [1]),
        ("ai_polished", "no"),
        ("duration_s", "4.2"),
    ],
)
def test_every_analysis_field_is_constrained(field: str, wrong: object) -> None:
    document = load(EXAMPLES / "signalpilot-analysis" / "valid" / "minimal.json")
    document["analysis"][field] = wrong
    assert errors_for("signalpilot-analysis", document) != []


def test_full_analysis_fixture_exercises_deploy_change_and_topology() -> None:
    analysis = load(EXAMPLES / "signalpilot-analysis" / "valid" / "full.json")["analysis"]
    deploy = analysis["deploy_change"]
    assert deploy["image_diffs"] and deploy["resource_diffs"] and deploy["env_diff"] and deploy["git"]
    assert analysis["topology"]["nodes"] and analysis["topology"]["edges"]
    assert analysis["log_clusters"]


def test_full_ingest_fixture_uses_every_record_field() -> None:
    lines = load(EXAMPLES / "ingest" / "valid" / "full.ndjson")
    record_fields = set(schema_for("ingest")["$defs"]["record"]["properties"])
    assert "schema" in lines[0] and "run" in lines[0]
    assert set().union(*lines[1:]) == record_fields
    assert {line["s"] for line in lines[1:]} == {True, False}


def readme_snippet() -> dict[str, Any]:
    """The schema-only validator snippet from the conformance guide, executed."""
    text = (ROOT / "docs" / "conformance.md").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"```python\n(.*?)```", text, re.S) if "def assert_conforms" in b]
    assert len(blocks) == 1, "docs/conformance.md needs exactly one python block defining assert_conforms"
    namespace: dict[str, Any] = {}
    exec(blocks[0], namespace)
    namespace["SPEC"] = ROOT
    return namespace


@pytest.mark.parametrize(
    ("window_start", "steady_s", "conforms"),
    [
        ('"2026-12-22T14:00:00Z"', "60", True),
        ('"2026-02-30T10:00:00Z"', "60", False),
        ('"2026-12-22T14:00:00Z"', "NaN", False),
        ('"2026-12-22T14:00:00Z"', "Infinity", False),
    ],
)
def test_readme_snippet_checks_formats_and_finite_numbers(
    window_start: str, steady_s: str, conforms: bool
) -> None:
    text = (
        '{"schema": "perfsage.run-context/1.0", "run_id": "r", "project": "p", '
        f'"window": {{"start": {window_start}}}, "load_profile": {{"steady_s": {steady_s}}}}}'
    )
    check = readme_snippet()["assert_conforms"]
    if conforms:
        check(text, "schemas/run-context/1.0.schema.json")
    else:
        with pytest.raises((AssertionError, ValueError)):
            check(text, "schemas/run-context/1.0.schema.json")


def test_docs_list_every_contract() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    guide = (ROOT / "docs" / "conformance.md").read_text(encoding="utf-8")
    fixtures = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    for key, contract in conform.CONTRACTS.items():
        assert f"`{contract.id}`" in readme, f"README.md does not list {contract.id}"
        assert f"| `{key}` | `{contract.id}` |" in guide, f"docs/conformance.md does not list {key}"
        assert f"## {key}\n" in fixtures, f"examples/README.md has no section for {key}"


def test_every_invalid_fixture_is_explained_in_the_fixture_readme() -> None:
    fixtures_readme = (EXAMPLES / "README.md").read_text(encoding="utf-8")
    for contract, cases in INVALID.items():
        for name in cases:
            assert f"| `{name}` |" in fixtures_readme, f"examples/README.md does not explain {contract}/{name}"
    for name in INVALID_FRAME:
        assert f"| `{name}` |" in fixtures_readme, f"examples/README.md does not explain invalid-frame/{name}"


@pytest.mark.parametrize("contract", SCHEMAS)
def test_every_integer_fits_a_signed_64_bit_integer(contract: str) -> None:
    schema = schema_for(contract)
    integers = [
        node
        for node in subschemas(schema)
        if node.get("type") == "integer" or (isinstance(node.get("type"), list) and "integer" in node["type"])
    ]
    for node in integers:
        assert node.get("maximum") == INT64_MAX, node
        assert node.get("minimum", INT64_MIN) >= INT64_MIN, node
        assert "minimum" in node, node


def test_frame_fixtures_are_registered() -> None:
    assert {p.name for p in (EXAMPLES / "ingest" / "invalid-frame").iterdir()} == set(INVALID_FRAME)


@pytest.mark.parametrize("name", sorted(INVALID_FRAME))
def test_invalid_frame_fails_in_frame_mode_only(name: str) -> None:
    path = EXAMPLES / "ingest" / "invalid-frame" / name
    assert conform.check_file("ingest", path).errors == []
    report = conform.check_file("ingest", path, frame=True)
    assert {(p.location, p.keyword, p.missing) for p in report.errors} == INVALID_FRAME[name]


@pytest.mark.parametrize("path", fixtures("ingest", "valid"), ids=case_id)
def test_valid_ingest_fixtures_are_valid_frames_unless_they_have_a_header(path: Path) -> None:
    has_header = "schema" in load(path)[0]
    keywords = {p.keyword for p in conform.check_file("ingest", path, frame=True).errors}
    assert keywords == ({"frame-header"} if has_header else set())


@pytest.mark.parametrize(("target_users", "conforms"), [("5", True), ("5.0", False), ("true", False)])
def test_guide_snippet_counts_only_true_integers(target_users: str, conforms: bool) -> None:
    text = (
        '{"schema": "perfsage.run-context/1.0", "run_id": "r", "project": "p", '
        f'"load_profile": {{"target_users": {target_users}}}}}'
    )
    check = readme_snippet()["assert_conforms"]
    if conforms:
        check(text, "schemas/run-context/1.0.schema.json")
    else:
        with pytest.raises(AssertionError):
            check(text, "schemas/run-context/1.0.schema.json")
