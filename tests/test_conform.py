"""Tests for tools/conform.py, the checker other repositories run in CI."""

from __future__ import annotations

import gzip
import subprocess
import sys
from pathlib import Path

import conform
import pytest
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
