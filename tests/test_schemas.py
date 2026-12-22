"""Conformance tests for the PerfSage shared contracts."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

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
}

# Each invalid fixture is wrong for exactly one reason: the errors it must produce,
# as (instance path, failing keyword, missing property for "required").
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
}


def load(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def schema_for(contract: str) -> dict[str, Any]:
    return load(ROOT / SCHEMAS[contract][0])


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


VALID_CASES = [(c, p) for c in SCHEMAS for p in fixtures(c, "valid")]
INVALID_CASES = [(c, p) for c in SCHEMAS for p in fixtures(c, "invalid")]


def case_id(value: object) -> str:
    return value.name if isinstance(value, Path) else str(value)


@pytest.mark.parametrize("contract", SCHEMAS)
def test_schema_is_valid_draft_2020_12(contract: str) -> None:
    schema = schema_for(contract)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert schema["$id"] == SCHEMAS[contract][1]
    Draft202012Validator.check_schema(schema)


@pytest.mark.parametrize("contract", SCHEMAS)
def test_fixture_coverage(contract: str) -> None:
    valid_stems = {p.stem for p in fixtures(contract, "valid")}
    assert {"minimal", "full"} <= valid_stems
    assert {p.name for p in fixtures(contract, "invalid")} == set(INVALID[contract])
    assert len(INVALID[contract]) >= 3


@pytest.mark.parametrize(("contract", "path"), VALID_CASES, ids=case_id)
def test_valid_fixture_passes(contract: str, path: Path) -> None:
    messages = [f"{e.json_path}: {e.message}" for e in errors_for(contract, load(path))]
    assert messages == []


@pytest.mark.parametrize(("contract", "path"), INVALID_CASES, ids=case_id)
def test_invalid_fixture_fails_for_its_documented_reason(contract: str, path: Path) -> None:
    found = {reason(e) for e in errors_for(contract, load(path))}
    assert found == INVALID[contract][path.name]


@pytest.mark.parametrize("stem", ["minimal", "full"])
def test_perfsage_yaml_and_json_fixtures_are_equivalent(stem: str) -> None:
    valid = EXAMPLES / "perfsage-yaml" / "valid"
    assert load(valid / f"{stem}.yaml") == load(valid / f"{stem}.json")


@pytest.mark.parametrize("contract", ["run-context", "signalpilot-analysis"])
def test_later_minor_versions_are_accepted(contract: str) -> None:
    document = load(EXAMPLES / contract / "valid" / "full.json")
    document["schema"] = document["schema"].replace("/1.0", "/1.7")
    document["added_in_1_7"] = {"kept": True}
    assert errors_for(contract, document) == []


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


def test_date_time_format_is_asserted() -> None:
    assert "date-time" in Draft202012Validator.FORMAT_CHECKER.checkers


@pytest.mark.parametrize("contract", SCHEMAS)
def test_anchored_patterns_reject_a_trailing_newline_without_format_assertion(contract: str) -> None:
    accepted: list[str] = []
    samples = {
        "date_time": "2026-12-22T14:00:00Z",
        "nullable_date_time": "2026-12-22T14:00:00Z",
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
    suffix = ".yaml" if contract == "perfsage-yaml" else ".json"
    found = x_keys(load(EXAMPLES / contract / "valid" / f"unknown-keys{suffix}"))
    depths = {depth for depth, _ in found}
    assert 0 in depths and max(depths) > 0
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


def readme_snippet() -> dict[str, Any]:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    block = re.search(r"```python\n(.*?)```", text, re.S)
    assert block is not None
    namespace: dict[str, Any] = {}
    exec(block.group(1), namespace)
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
