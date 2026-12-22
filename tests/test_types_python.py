"""The generated pydantic types round-trip every valid fixture and reject shape errors."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from perfsage_spec import SpecModel, ingest, live, loadtest, perfsage_yaml, run_context, signalpilot_analysis
from pydantic import TypeAdapter, ValidationError

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"

ROOT_TYPES: dict[str, Any] = {
    "run-context": run_context.RunContext,
    "perfsage-yaml": perfsage_yaml.PerfsageYaml,
    "signalpilot-analysis": signalpilot_analysis.SignalPilotAnalysis,
    "ingest": ingest.IngestLine,
    "live-run-created": live.RunCreated,
    "live-frame-ack": live.FrameAck,
    "live-run-finished": live.RunFinished,
    "loadtest-start": loadtest.StartRequest,
    "loadtest-end": loadtest.EndRequest,
    "loadtest-started": loadtest.RunStarted,
    "loadtest-ended": loadtest.RunEnded,
    "loadtest-status": loadtest.RunStatus,
}


def documents(path: Path) -> Iterator[str]:
    """The JSON documents in a fixture: one per line for NDJSON, none for an empty body."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".ndjson":
        yield from (line.removesuffix("\r") for line in text.splitlines())
    elif text:
        yield text


def same(a: Any, b: Any) -> bool:
    """JSON equality: numbers compare by value (100 == 100.0), booleans never equal numbers."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and bool(a == b)


def parse(contract: str, text: str) -> SpecModel:
    typed = TypeAdapter(ROOT_TYPES[contract]).validate_json(text)
    assert isinstance(typed, SpecModel)
    return typed


VALID = [
    (contract.name, path)
    for contract in sorted(EXAMPLES.iterdir())
    if contract.is_dir()
    for path in sorted((contract / "valid").iterdir())
    if path.suffix in (".json", ".ndjson")
]
REJECTED: list[str] = json.loads((ROOT / "types" / "rejected-fixtures.json").read_text(encoding="utf-8"))["fixtures"]


def test_every_contract_has_a_root_type() -> None:
    assert {p.name for p in EXAMPLES.iterdir() if p.is_dir()} == set(ROOT_TYPES)


@pytest.mark.parametrize(("contract", "path"), VALID, ids=lambda v: v.name if isinstance(v, Path) else str(v))
def test_valid_fixture_round_trips(contract: str, path: Path) -> None:
    for text in documents(path):
        typed = parse(contract, text)
        wire = typed.to_wire()
        assert same(wire, json.loads(text)), f"{path.name}: {wire}"
        assert same(json.loads(typed.to_json()), wire)


@pytest.mark.parametrize("fixture", REJECTED)
def test_shape_errors_are_rejected(fixture: str) -> None:
    contract = fixture.split("/")[0]
    failures = 0
    for text in documents(EXAMPLES / fixture):
        try:
            parse(contract, text)
        except ValidationError:
            failures += 1
    assert failures > 0, f"{fixture} parsed without error"


def test_renamed_fields_use_the_wire_name_in_json_and_a_safe_python_attribute() -> None:
    context = run_context.RunContext(schema="perfsage.run-context/1.0", run_id="r", project="p")
    assert context.schema_ == "perfsage.run-context/1.0"
    assert context.to_wire() == {"schema": "perfsage.run-context/1.0", "run_id": "r", "project": "p"}
    by_name = run_context.RunContext.model_validate({"schema_": "perfsage.run-context/1.0", "run_id": "r", "project": "p"})
    assert by_name == context


def test_unset_optional_fields_are_omitted_and_none_is_never_written_for_them() -> None:
    context = run_context.RunContext.model_validate(
        {"schema": "perfsage.run-context/1.0", "run_id": "r", "project": "p", "scenario": "s"}
    )
    context.scenario = None
    assert "scenario" not in context.to_wire()


def test_null_is_rejected_where_the_contract_says_omit() -> None:
    with pytest.raises(ValidationError, match="scenario"):
        run_context.RunContext.model_validate(
            {"schema": "perfsage.run-context/1.0", "run_id": "r", "project": "p", "scenario": None}
        )


def test_explicit_null_is_kept_where_the_contract_allows_it() -> None:
    window = run_context.Window.model_validate({"start": "2026-12-22T14:00:00Z", "end": None})
    assert window.to_wire() == {"start": "2026-12-22T14:00:00Z", "end": None}
    assert run_context.Window(start="2026-12-22T14:00:00Z").to_wire() == {"start": "2026-12-22T14:00:00Z"}


def test_unknown_fields_are_preserved_on_nested_models() -> None:
    text = (EXAMPLES / "run-context" / "valid" / "unknown-keys.json").read_text(encoding="utf-8")
    context = run_context.RunContext.model_validate_json(text)
    assert context.release is not None and context.release.model_extra == {"x_channel": "beta"}


def test_ingest_lines_are_told_apart_by_the_schema_key() -> None:
    adapter: TypeAdapter[ingest.IngestLine] = TypeAdapter(ingest.IngestLine)
    header = adapter.validate_python({"schema": "perfsage.ingest/0"})
    record = adapter.validate_python({"t": 1, "e": 2, "l": "a", "s": True})
    assert isinstance(header, ingest.IngestHeader) and isinstance(record, ingest.IngestRecord)


def test_evidence_is_parsed_into_the_type_named_by_its_tag() -> None:
    text = (EXAMPLES / "signalpilot-analysis" / "valid" / "full.json").read_text(encoding="utf-8")
    analysis = signalpilot_analysis.SignalPilotAnalysis.model_validate_json(text).analysis
    kinds = {type(e).__name__ for finding in analysis.findings for e in finding.evidence}
    assert kinds == {"Signal", "LogCluster", "GitChange"}


def test_project_file_version_keeps_its_json_type() -> None:
    for version in (0.1, "0.1"):
        project = perfsage_yaml.PerfsageYaml.model_validate({"version": version, "project": "p"})
        assert project.to_wire()["version"] == version and type(project.to_wire()["version"]) is type(version)
    with pytest.raises(ValidationError):
        perfsage_yaml.PerfsageYaml.model_validate({"version": "0.2", "project": "p"})


def test_start_request_is_a_run_context() -> None:
    assert loadtest.StartRequest is run_context.RunContext
