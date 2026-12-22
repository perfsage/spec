"""Conformance tests for the PerfSage shared contracts."""

from __future__ import annotations

import copy
import json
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

# Each invalid fixture is wrong for exactly one reason: (instance path, failing keyword).
INVALID: dict[str, dict[str, tuple[str, str]]] = {
    "run-context": {
        "missing-run-id.json": ("$", "required"),
        "major-version-2.json": ("$.schema", "pattern"),
        "bad-testbed-fingerprint.json": ("$.environment.testbed_fingerprint", "pattern"),
        "window-without-start.json": ("$.window", "required"),
        "timestamp-without-offset.json": ("$.window.start", "pattern"),
        "unknown-field-source.json": ("$.field_sources['release.version']", "enum"),
    },
    "perfsage-yaml": {
        "unsupported-version.yaml": ("$.version", "enum"),
        "percentile-without-method.yaml": ("$.slos[0]", "required"),
        "unknown-slo-metric.yaml": ("$.slos[0].metric", "enum"),
        "notify-url-in-url-env.yaml": ("$.integrations.notify[0].url_env", "pattern"),
        "notify-inline-url.yaml": ("$.integrations.notify[0]", "not"),
    },
    "signalpilot-analysis": {
        "confidence-above-one.json": ("$.analysis.findings[0].confidence", "maximum"),
        "unknown-evidence-type.json": ("$.analysis.findings[0].evidence[0]", "oneOf"),
        "unknown-coverage-status.json": ("$.analysis.source_coverage[0].status", "enum"),
        "missing-degraded.json": ("$.analysis", "required"),
        "window-without-baseline.json": ("$.analysis.window", "required"),
    },
}


def load(path: Path) -> Any:
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def schema_for(contract: str) -> dict[str, Any]:
    return load(ROOT / SCHEMAS[contract][0])


def errors_for(contract: str, instance: Any) -> list[ValidationError]:
    return list(Draft202012Validator(schema_for(contract)).iter_errors(instance))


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
    found = {(e.json_path, e.validator) for e in errors_for(contract, load(path))}
    assert found == {INVALID[contract][path.name]}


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
    assert [e.validator for e in errors_for("perfsage-yaml", document)] == ["required"]


def test_load_profile_is_identical_in_run_context_and_project_file() -> None:
    run_context = copy.deepcopy(schema_for("run-context")["$defs"]["load_profile"])
    project = copy.deepcopy(schema_for("perfsage-yaml")["$defs"]["load_profile"])
    assert run_context == project
