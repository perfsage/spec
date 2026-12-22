"""Tests for tools/conform.py, the checker other repositories run in CI."""

from __future__ import annotations

import gzip
import json
import random
import subprocess
import sys
import tracemalloc
from pathlib import Path
from typing import Any

import conform
import pytest
import yaml
import zstandard

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
SCRIPT = ROOT / "tools" / "conform.py"
FULL_INGEST = EXAMPLES / "ingest" / "valid" / "full.ndjson"
RECORD = b'{"t":1797948000000,"e":182,"l":"GET /cart","s":true}\n'


def problems(report: conform.Report, kind: str = "errors") -> set[tuple[str, str]]:
    return {(p.location, p.keyword) for p in getattr(report, kind)}


@pytest.mark.parametrize(
    ("suffix", "compress"),
    [
        (".ndjson.gz", gzip.compress),
        (".ndjson.zst", zstandard.ZstdCompressor().compress),
    ],
)
def test_compressed_ingest_files_are_read(tmp_path: Path, suffix: str, compress: object) -> None:
    assert callable(compress)
    path = tmp_path / f"run{suffix}"
    path.write_bytes(compress(FULL_INGEST.read_bytes()))
    report = conform.check_file("ingest", path)
    assert report.errors == []
    assert report.documents == 4


def test_streamed_zstd_frames_without_a_content_size_are_read(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson.zst"
    with path.open("wb") as out, zstandard.ZstdCompressor().stream_writer(out) as writer:
        writer.write(FULL_INGEST.read_bytes())
    assert conform.check_file("ingest", path).errors == []


def test_corrupt_compressed_file_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson.gz"
    path.write_bytes(b"not gzip at all")
    assert problems(conform.check_file("ingest", path)) == {("file", "compression")}


@pytest.mark.parametrize("name", ["run.json", "run.jsonl", "run.ndjson.bz2", "run.gz"])
def test_ingest_file_names_follow_the_protocol(tmp_path: Path, name: str) -> None:
    path = tmp_path / name
    path.write_bytes(RECORD)
    assert problems(conform.check_file("ingest", path)) == {("file", "file-extension")}


def test_compression_is_only_defined_for_ingest(tmp_path: Path) -> None:
    path = tmp_path / "context.json.gz"
    path.write_bytes(gzip.compress((EXAMPLES / "run-context" / "valid" / "minimal.json").read_bytes()))
    assert problems(conform.check_file("run-context", path)) == {("file", "file-extension")}


@pytest.mark.parametrize("content", [b"", b'{"schema":"perfsage.ingest/0"}\n'])
def test_ingest_without_records_is_valid_with_a_warning(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "empty.ndjson"
    path.write_bytes(content)
    report = conform.check_file("ingest", path)
    assert report.errors == []
    assert problems(report, "warnings") == {("file", "no-records")}


@pytest.mark.parametrize(
    "content",
    [b"\xef\xbb\xbf" + RECORD, b'{"t":1797948000000,"e":182,"l":"GET /caf\xe9","s":true}\n'],
    ids=["byte-order-mark", "latin-1"],
)
def test_ingest_must_be_utf8_without_a_byte_order_mark(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "run.ndjson"
    path.write_bytes(content)
    assert problems(conform.check_file("ingest", path)) == {("file", "encoding")}


def test_a_non_object_line_fails_the_schema(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson"
    path.write_bytes(RECORD + b"[1, 2]\n")
    assert problems(conform.check_file("ingest", path)) == {("line 2: $", "type")}


def test_empty_body_is_valid_only_for_the_end_request(tmp_path: Path) -> None:
    path = tmp_path / "body.json"
    path.write_bytes(b"")
    assert conform.check_file("loadtest-end", path).errors == []
    assert conform.check_file("loadtest-end", path).documents == 0
    assert problems(conform.check_file("loadtest-started", path)) == {("file", "json")}


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        (
            b'{"schema":"perfsage.run-context/1.0","run_id":"r","project":"p","load_profile":{"steady_s":-Infinity}}',
            ("$.load_profile.steady_s", "non-finite"),
        ),
        (b'{"schema":"perfsage.run-context/1.0","run_id":"r","run_id":"s","project":"p"}', ("file", "duplicate-key")),
        (b'{"schema":"perfsage.run-context/1.0",', ("file", "json")),
    ],
)
def test_json_documents_reject_non_finite_numbers_duplicates_and_bad_json(
    tmp_path: Path, text: bytes, problem: tuple[str, str]
) -> None:
    path = tmp_path / "context.json"
    path.write_bytes(text)
    assert problems(conform.check_file("run-context", path)) == {problem}


def test_yaml_non_finite_numbers_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "perfsage.yaml"
    path.write_text(
        "version: 0.1\nproject: p\nslos:\n  - {name: a, label: '*', metric: throughput_rps, "
        "threshold: .inf, comparison: gte}\n",
        encoding="utf-8",
    )
    assert problems(conform.check_file("perfsage-yaml", path)) == {("$.slos[0].threshold", "non-finite")}


def test_unknown_keys_in_perfsage_yaml_are_warnings() -> None:
    report = conform.check_file("perfsage-yaml", EXAMPLES / "perfsage-yaml" / "valid" / "unknown-keys.yaml")
    assert report.errors == []
    assert problems(report, "warnings") == {
        ("$.x_added_later", "unknown-key"),
        ("$.slos[0].x_owner", "unknown-key"),
        ("$.integrations.reveal.x_timeout_s", "unknown-key"),
    }


def test_a_known_project_file_has_no_warnings() -> None:
    report = conform.check_file("perfsage-yaml", EXAMPLES / "perfsage-yaml" / "valid" / "full.yaml")
    assert (report.errors, report.warnings) == ([], [])


def test_window_order_compares_instants_not_text(tmp_path: Path) -> None:
    path = tmp_path / "context.json"
    path.write_text(
        '{"schema":"perfsage.run-context/1.0","run_id":"r","project":"p",'
        '"window":{"start":"2026-12-22T19:30:00+05:30","end":"2026-12-22T14:00:00.5Z"}}',
        encoding="utf-8",
    )
    assert conform.check_file("run-context", path).errors == []


def test_unknown_contract_raises_with_the_known_ones() -> None:
    with pytest.raises(KeyError, match="run-context"):
        conform.check_file("run-contxt", EXAMPLES / "run-context" / "valid" / "minimal.json")


def test_main_returns_0_for_conforming_files(capsys: pytest.CaptureFixture[str]) -> None:
    files = [str(p) for p in sorted((EXAMPLES / "ingest" / "valid").iterdir())]
    assert conform.main(["ingest", *files]) == 0
    out = capsys.readouterr().out
    assert out.count("ok ") == len(files)


def test_main_returns_1_and_names_the_location(capsys: pytest.CaptureFixture[str]) -> None:
    path = EXAMPLES / "ingest" / "invalid" / "negative-elapsed.ndjson"
    assert conform.main(["ingest", str(path)]) == 1
    out = capsys.readouterr().out
    assert f"FAIL {path}: line 1: $.e: " in out
    assert "[minimum]" in out


def test_main_returns_2_for_usage_and_io_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert conform.main(["no-such-contract", str(FULL_INGEST)]) == 2
    assert "unknown contract 'no-such-contract'" in capsys.readouterr().err
    assert conform.main(["ingest", str(tmp_path / "missing.ndjson")]) == 2
    assert "missing.ndjson" in capsys.readouterr().err


def test_main_lists_contracts(capsys: pytest.CaptureFixture[str]) -> None:
    assert conform.main(["--list"]) == 0
    out = capsys.readouterr().out
    for key, contract in conform.CONTRACTS.items():
        assert key in out and contract.id in out


def test_script_runs_as_a_command() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "run-context", str(EXAMPLES / "run-context" / "valid" / "full.json")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.startswith("ok ")


def test_spec_dir_can_point_at_a_vendored_copy(tmp_path: Path) -> None:
    vendored = tmp_path / "spec"
    (vendored / "schemas" / "live-frame-ack").mkdir(parents=True)
    (vendored / "schemas" / "live-frame-ack" / "0.schema.json").write_text(
        (ROOT / "schemas" / "live-frame-ack" / "0.schema.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    path = EXAMPLES / "live-frame-ack" / "valid" / "minimal.json"
    assert conform.main(["--spec-dir", str(vendored), "live-frame-ack", str(path)]) == 0
    assert conform.main(["--spec-dir", str(tmp_path / "nowhere"), "live-frame-ack", str(path)]) == 2


def test_integral_floats_are_not_integers_in_any_contract(tmp_path: Path) -> None:
    path = tmp_path / "ack.json"
    path.write_text('{"ack": 3.0, "abort": false, "reason": null}', encoding="utf-8")
    assert problems(conform.check_file("live-frame-ack", path)) == {("$.ack", "type")}


def test_booleans_are_not_integers(tmp_path: Path) -> None:
    path = tmp_path / "ack.json"
    path.write_text('{"ack": true, "abort": false, "reason": null}', encoding="utf-8")
    assert problems(conform.check_file("live-frame-ack", path)) == {("$.ack", "type")}


def test_lone_surrogates_in_keys_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson"
    path.write_text('{"t":1797948000000,"e":182,"l":"GET /cart","s":true,"x_\\ud800":1}\n', encoding="utf-8")
    assert {p.keyword for p in conform.check_file("ingest", path).errors} == {"surrogate"}


def test_a_surrogate_pair_is_one_valid_character(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson"
    path.write_text('{"t":1797948000000,"e":182,"l":"GET /\\ud83d\\ude00","s":true}\n', encoding="utf-8")
    assert conform.check_file("ingest", path).errors == []


def test_overflowing_numbers_are_named_as_such(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson"
    path.write_text('{"t":1797948000000,"e":1e400,"l":"GET /cart","s":true}\n', encoding="utf-8")
    [problem] = conform.check_file("ingest", path).errors
    assert (problem.location, problem.keyword) == ("line 1: $.e", "non-finite")
    assert "overflows a 64-bit float" in problem.message


@pytest.mark.parametrize("suffix", [".json", ".ndjson"])
def test_deep_nesting_is_a_json_problem_not_a_crash(tmp_path: Path, suffix: str) -> None:
    path = tmp_path / f"deep{suffix}"
    path.write_text("[" * 100_000 + "\n", encoding="utf-8")
    contract = "ingest" if suffix == ".ndjson" else "run-context"
    [problem] = conform.check_file(contract, path).errors
    assert problem.keyword == "json"
    assert "nested too deeply" in problem.message


def test_deeply_nested_valid_json_is_reported_not_raised(tmp_path: Path) -> None:
    path = tmp_path / "context.json"
    nested = "[" * 5000 + "]" * 5000
    path.write_text(
        '{"schema":"perfsage.run-context/1.0","run_id":"r","project":"p","x_deep":' + nested + "}", encoding="utf-8"
    )
    [problem] = conform.check_file("run-context", path).errors
    assert (problem.location, problem.keyword) == ("file", "json")
    assert "nested too deeply" in problem.message


def test_duplicate_keys_in_yaml_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "perfsage.yaml"
    path.write_text("version: 0.1\nproject: p\nproject: q\n", encoding="utf-8")
    [problem] = conform.check_file("perfsage-yaml", path).errors
    assert (problem.location, problem.keyword) == ("file", "duplicate-key")
    assert "'project'" in problem.message and "line 3" in problem.message


def test_yaml_merge_keys_are_not_duplicates(tmp_path: Path) -> None:
    path = tmp_path / "perfsage.yaml"
    path.write_text(
        "version: 0.1\nproject: p\nx_base: &base {label: '*', comparison: gte}\n"
        "slos:\n  - <<: *base\n    name: a\n    metric: throughput_rps\n    threshold: 5\n",
        encoding="utf-8",
    )
    assert conform.check_file("perfsage-yaml", path).errors == []


def test_errors_are_capped_per_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "run.ndjson"
    path.write_bytes(b'{"t":-1,"e":182,"l":"GET /cart","s":true}\n' * 250)
    report = conform.check_file("ingest", path)
    assert len(report.errors) == conform.MAX_ERRORS == 100
    assert report.suppressed == 150
    assert conform.main(["ingest", str(path)]) == 1
    out = capsys.readouterr().out
    assert out.count("FAIL ") == 101
    assert f"FAIL {path}: +150 more problems" in out


def test_carriage_returns_inside_a_line_are_not_line_breaks(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson"
    path.write_bytes(b'{"t":1797948000000,\r"e":182,"l":"GET /cart","s":true}\r\n')
    report = conform.check_file("ingest", path)
    assert report.errors == []
    assert report.documents == 1


def test_invalid_utf8_names_its_line(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson"
    path.write_bytes(RECORD + b'{"t":1797948000000,"e":182,"l":"GET /caf\xe9","s":true}\n')
    [problem] = conform.check_file("ingest", path).errors
    assert (problem.location, problem.keyword) == ("file", "encoding")
    assert "line 2" in problem.message


def test_truncated_gzip_is_a_compression_error(tmp_path: Path) -> None:
    path = tmp_path / "run.ndjson.gz"
    path.write_bytes(gzip.compress(FULL_INGEST.read_bytes() * 50)[:-20])
    assert ("file", "compression") in problems(conform.check_file("ingest", path))


@pytest.mark.parametrize("suffix", [".ndjson", ".ndjson.gz", ".ndjson.zst"])
def test_large_ingest_files_are_streamed_with_bounded_memory(tmp_path: Path, suffix: str) -> None:
    records = 4000
    line = b'{"t":1797948000000,"e":182,"l":"GET /cart","s":false,"m":"' + b"x" * 2000 + b'"}\n'
    data = line * records
    path = tmp_path / f"big{suffix}"
    if suffix == ".ndjson.gz":
        path.write_bytes(gzip.compress(data, compresslevel=1))
    elif suffix == ".ndjson.zst":
        with path.open("wb") as out, zstandard.ZstdCompressor().stream_writer(out) as writer:
            writer.write(data)
    else:
        path.write_bytes(data)
    tracemalloc.start()
    try:
        report = conform.check_file("ingest", path)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert report.errors == []
    assert report.documents == records
    assert len(data) > 8_000_000
    assert peak < 2_000_000, f"peak {peak} bytes while checking {len(data)} bytes"


def test_frame_mode_rejects_a_header_on_any_line(tmp_path: Path) -> None:
    path = tmp_path / "frame.ndjson"
    path.write_bytes(RECORD + b'{"schema":"perfsage.ingest/0"}\n')
    assert problems(conform.check_file("ingest", path, frame=True)) == {("line 2", "frame-header")}


def test_frame_mode_is_only_for_ingest(capsys: pytest.CaptureFixture[str]) -> None:
    path = EXAMPLES / "live-frame-ack" / "valid" / "minimal.json"
    with pytest.raises(ValueError, match="ingest"):
        conform.check_file("live-frame-ack", path, frame=True)
    assert conform.main(["--frame", "live-frame-ack", str(path)]) == 2
    assert "--frame" in capsys.readouterr().err


def test_main_frame_mode(capsys: pytest.CaptureFixture[str]) -> None:
    header_first = EXAMPLES / "ingest" / "invalid-frame" / "header-first.ndjson"
    records_only = EXAMPLES / "ingest" / "valid" / "minimal.ndjson"
    assert conform.main(["--frame", "ingest", str(records_only)]) == 0
    assert conform.main(["--frame", "ingest", str(header_first)]) == 1
    assert "[frame-header]" in capsys.readouterr().out


def fixture_documents(contract: str) -> list[Any]:
    documents: list[Any] = []
    for kind in ("valid", "invalid"):
        for path in sorted((EXAMPLES / contract / kind).iterdir()):
            text = path.read_text(encoding="utf-8", errors="replace")
            for chunk in text.splitlines() if path.suffix == ".ndjson" else [text]:
                try:
                    documents.append(yaml.safe_load(chunk) if path.suffix == ".yaml" else json.loads(chunk))
                except (ValueError, yaml.YAMLError):
                    continue
    return documents


@pytest.mark.parametrize("contract", sorted(conform.CONTRACTS))
def test_quick_check_never_disagrees_with_the_validator_on_fixtures(contract: str) -> None:
    schema = conform.load_schema(ROOT, conform.CONTRACTS[contract])
    quick = conform.compile_quick(schema)
    validator = conform.make_validator(schema)
    for document in fixture_documents(contract):
        assert quick(document) in (None, validator.is_valid(document)), document


def test_quick_check_decides_random_ingest_lines_exactly_like_the_validator() -> None:
    schema = conform.load_schema(ROOT, conform.CONTRACTS["ingest"])
    quick = conform.compile_quick(schema)
    validator = conform.make_validator(schema)
    values: list[object] = [0, 1, -1, 1.0, 1.5, 2**63 - 1, 2**63, True, False, "", "GET /cart", None, [], {}]
    keys = ["t", "e", "l", "s", "c", "m", "b", "sb", "u", "tid", "g", "lat", "con", "x_extra"]
    generator = random.Random(20261223)
    decided = 0
    for _ in range(5000):
        document: dict[str, Any] = {key: generator.choice(values) for key in generator.sample(keys, generator.randint(0, len(keys)))}
        if generator.random() < 0.5:
            document.update({"t": 1797948000000, "e": 12, "l": "GET /cart", "s": True})
        verdict = quick(document)
        if verdict is not None:
            decided += 1
            assert verdict == validator.is_valid(document), document
    assert decided == 5000


def test_quick_check_accepts_every_valid_ingest_record() -> None:
    quick = conform.compile_quick(conform.load_schema(ROOT, conform.CONTRACTS["ingest"]))
    for path in sorted((EXAMPLES / "ingest" / "valid").iterdir()):
        for line in path.read_text(encoding="utf-8").splitlines():
            document = json.loads(line)
            if "schema" not in document:
                assert quick(document) is True, line
