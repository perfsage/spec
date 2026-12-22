#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]>=4.18", "pyyaml>=6.0", "zstandard>=0.22"]
# ///
"""Check files against the PerfSage contracts.

    uv run perfsage-spec/tools/conform.py ingest results.ndjson.zst
    uv run perfsage-spec/tools/conform.py run-context run-context.json
    uv run perfsage-spec/tools/conform.py --list

Beyond the JSON Schema (with ``date-time`` format assertion) it enforces the rules the schemas
cannot express: strict UTF-8 without a byte-order mark, finite numbers, no duplicate keys,
``window.end`` not before ``window.start``, and for ingest files the NDJSON framing (file names,
gzip/zstd, no blank lines, a header only on the first line). Unknown keys in ``perfsage.yaml``
are reported as warnings. Exit status: 0 all files conform, 1 a file does not, 2 usage or I/O error.
"""

from __future__ import annotations

import argparse
import calendar
import gzip
import io
import json
import math
import re
import sys
import zlib
from collections.abc import Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

import yaml
import zstandard
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

SPEC_DIR = Path(__file__).resolve().parent.parent

Kind = Literal["json", "yaml", "ndjson"]


@dataclass(frozen=True)
class Contract:
    """One contract: its id, its schema relative to the spec directory and how files are framed."""

    id: str
    schema: str
    kind: Kind
    summary: str
    empty_body: bool = False
    run_context_at: str | None = None


CONTRACTS: dict[str, Contract] = {
    "run-context": Contract(
        "perfsage.run-context/1.0", "schemas/run-context/1.0.schema.json", "json", "Run Context", run_context_at="$"
    ),
    "perfsage-yaml": Contract(
        "perfsage.perfsage-yaml/0.1", "schemas/perfsage-yaml/0.1.schema.json", "yaml", "perfsage.yaml project file"
    ),
    "signalpilot-analysis": Contract(
        "perfsage.signalpilot.analysis/1.0",
        "schemas/signalpilot-analysis/1.0.schema.json",
        "json",
        "signalpilot analyze --format json output",
    ),
    "ingest": Contract(
        "perfsage.ingest/0", "schemas/ingest/0.schema.json", "ndjson", "Ingest NDJSON file or live-run frame body"
    ),
    "live-run-created": Contract(
        "perfsage.live.run-created/0",
        "schemas/live-run-created/0.schema.json",
        "json",
        "Response to POST /api/live/runs",
    ),
    "live-frame-ack": Contract(
        "perfsage.live.frame-ack/0",
        "schemas/live-frame-ack/0.schema.json",
        "json",
        "Response to POST /api/live/runs/{id}/frames",
    ),
    "live-run-finished": Contract(
        "perfsage.live.run-finished/0",
        "schemas/live-run-finished/0.schema.json",
        "json",
        "Response to POST /api/live/runs/{id}/finish",
    ),
    "loadtest-start": Contract(
        "perfsage.loadtest.start/0",
        "schemas/loadtest-start/0.schema.json",
        "json",
        "Body of POST /api/loadtest/runs",
        run_context_at="$",
    ),
    "loadtest-end": Contract(
        "perfsage.loadtest.end/0",
        "schemas/loadtest-end/0.schema.json",
        "json",
        "Body of POST /api/loadtest/runs/{run_id}/end",
        empty_body=True,
    ),
    "loadtest-started": Contract(
        "perfsage.loadtest.started/0",
        "schemas/loadtest-started/0.schema.json",
        "json",
        "Response to POST /api/loadtest/runs",
    ),
    "loadtest-ended": Contract(
        "perfsage.loadtest.ended/0",
        "schemas/loadtest-ended/0.schema.json",
        "json",
        "Response to POST /api/loadtest/runs/{run_id}/end",
    ),
    "loadtest-status": Contract(
        "perfsage.loadtest.status/0",
        "schemas/loadtest-status/0.schema.json",
        "json",
        "Response to GET /api/loadtest/runs/{run_id}",
    ),
}

INGEST_SUFFIXES = (".ndjson", ".ndjson.gz", ".ndjson.zst")
COMPRESSED_SUFFIXES = {".gz", ".zst", ".zstd", ".bz2", ".xz", ".zip"}
TIMESTAMP = re.compile(
    r"([0-9]{4})-([0-9]{2})-([0-9]{2})[Tt]([0-9]{2}):([0-9]{2}):([0-9]{2})(\.[0-9]+)?([Zz]|([+-])([0-9]{2}):([0-9]{2}))"
)
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass(frozen=True)
class Problem:
    """Where a file breaks a contract (an error) or looks suspicious (a warning)."""

    location: str
    keyword: str
    message: str
    missing: str | None = None

    def __str__(self) -> str:
        return f"{self.location}: {self.message} [{self.keyword}]"


@dataclass
class Report:
    path: Path
    contract: str
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    documents: int = 0


class DuplicateKeyError(ValueError):
    pass


def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate key {key!r}")
        result[key] = value
    return result


def parse_json(text: str) -> Any:
    """Parse JSON; NaN and Infinity become floats so that their location can be reported."""
    return json.loads(text, object_pairs_hook=reject_duplicates, parse_constant=float)


def json_path(parts: tuple[str | int, ...]) -> str:
    path = "$"
    for part in parts:
        if isinstance(part, int):
            path += f"[{part}]"
        elif IDENTIFIER.fullmatch(part):
            path += f".{part}"
        else:
            path += f"[{part!r}]"
    return path


def non_finite(node: Any, parts: tuple[str | int, ...] = ()) -> Iterator[tuple[str | int, ...]]:
    if isinstance(node, float) and not math.isfinite(node):
        yield parts
    elif isinstance(node, dict):
        for key, value in node.items():
            yield from non_finite(value, (*parts, str(key)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from non_finite(value, (*parts, index))


def instant(text: str) -> Fraction:
    """Seconds since the epoch of an RFC 3339 timestamp, exact, leap second included."""
    match = TIMESTAMP.fullmatch(text)
    if match is None:
        raise ValueError(f"not an RFC 3339 timestamp with an offset: {text!r}")
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    offset = 0
    if match.group(9) is not None:
        offset = (int(match.group(10)) * 60 + int(match.group(11))) * 60
        offset = offset if match.group(9) == "+" else -offset
    base = calendar.timegm((year, month, day, hour, minute, min(second, 59), 0, 0, 0))
    fraction = Fraction(match.group(7)) if match.group(7) else Fraction(0)
    return Fraction(base + max(second - 59, 0) - offset) + fraction


def window_problems(document: Any, at: str) -> list[Problem]:
    target = document
    for part in at.removeprefix("$").split(".")[1:]:
        target = target.get(part) if isinstance(target, dict) else None
    window = target.get("window") if isinstance(target, dict) else None
    if not isinstance(window, dict):
        return []
    start, end = window.get("start"), window.get("end")
    if not isinstance(start, str) or not isinstance(end, str):
        return []
    if instant(end) < instant(start):
        location = f"{at}.window.end"
        return [Problem(location, "window-order", f"window.end {end!r} is before window.start {start!r}")]
    return []


def unknown_keys(schema: dict[str, Any], node: dict[str, Any], document: Any, path: str) -> Iterator[Problem]:
    ref = node.get("$ref")
    if isinstance(ref, str):
        node = schema["$defs"][ref.removeprefix("#/$defs/")]
    properties = node.get("properties")
    if isinstance(properties, dict) and isinstance(document, dict):
        for key, value in document.items():
            where = json_path((key,)).replace("$", path, 1)
            if key in properties:
                yield from unknown_keys(schema, properties[key], value, where)
            else:
                yield Problem(where, "unknown-key", f"{key!r} is not defined by the contract; check for a typo")
    items = node.get("items")
    if isinstance(items, dict) and isinstance(document, list):
        for index, value in enumerate(document):
            yield from unknown_keys(schema, items, value, f"{path}[{index}]")


def schema_problems(validator: Draft202012Validator, document: Any, prefix: str) -> list[Problem]:
    problems: list[Problem] = []
    for error in validator.iter_errors(document):
        missing = error.message.split("'")[1] if error.validator == "required" else None
        problems.append(Problem(prefix + error.json_path, str(error.validator), error.message, missing))
    return problems


def check_document(
    contract: Contract, validator: Draft202012Validator, document: Any, prefix: str
) -> list[Problem]:
    """Schema and rule problems of one parsed document; *prefix* locates it in its file."""
    bad_numbers = list(non_finite(document))
    if bad_numbers:
        return [
            Problem(prefix + json_path(parts), "non-finite", "NaN and Infinity are not JSON numbers")
            for parts in bad_numbers
        ]
    problems = schema_problems(validator, document, prefix)
    if problems:
        return problems
    if contract.run_context_at is not None:
        problems.extend(window_problems(document, contract.run_context_at))
    if contract.kind == "ndjson" and isinstance(document, dict) and "schema" in document:
        problems.extend(window_problems(document, "$.run"))
    return [Problem(prefix + p.location, p.keyword, p.message, p.missing) for p in problems]


def decompress(name: str, raw: bytes) -> bytes:
    if name.endswith(".gz"):
        return gzip.decompress(raw)
    if name.endswith(".zst"):
        with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(raw)) as reader:
            return reader.read()
    return raw


def file_name_problem(contract: Contract, name: str) -> Problem | None:
    if contract.kind == "ndjson":
        if not name.endswith(INGEST_SUFFIXES):
            return Problem("file", "file-extension", f"ingest files are named {', '.join(INGEST_SUFFIXES)}: {name}")
    elif Path(name).suffix in COMPRESSED_SUFFIXES:
        return Problem("file", "file-extension", f"only ingest files may be compressed: {name}")
    return None


def decode(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        raise UnicodeError("starts with a UTF-8 byte-order mark")
    return raw.decode("utf-8")


def load_schema(spec_dir: Path, contract: Contract) -> dict[str, Any]:
    path = spec_dir / contract.schema
    schema = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(schema, dict):
        raise ValueError(f"{path}: a schema must be a JSON object, got {type(schema).__name__}")
    return schema


def make_validator(schema: dict[str, Any]) -> Draft202012Validator:
    if "date-time" not in Draft202012Validator.FORMAT_CHECKER.checkers:
        raise RuntimeError("date-time format assertion is unavailable: install jsonschema[format]")
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def check_ndjson(contract: Contract, validator: Draft202012Validator, text: str, report: Report) -> None:
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    records = 0
    for number, raw_line in enumerate(lines, start=1):
        line = raw_line.removesuffix("\r")
        where = f"line {number}"
        if line.strip() == "":
            report.errors.append(Problem(where, "blank-line", "blank lines are not allowed"))
            continue
        try:
            document = parse_json(line)
        except DuplicateKeyError as error:
            report.errors.append(Problem(where, "duplicate-key", str(error)))
            continue
        except ValueError as error:
            report.errors.append(Problem(where, "json", f"not a JSON value: {error}"))
            continue
        report.documents += 1
        is_header = isinstance(document, dict) and "schema" in document
        if is_header and number > 1:
            report.errors.append(Problem(where, "header-position", "only the first line may be a header"))
        if not is_header:
            records += 1
        report.errors.extend(check_document(contract, validator, document, f"{where}: "))
    if records == 0:
        report.warnings.append(Problem("file", "no-records", "the file contains no request records"))


def check_file(contract_key: str, path: Path, spec_dir: Path = SPEC_DIR) -> Report:
    """Check one file. Raises KeyError for an unknown contract and OSError when a file cannot be read."""
    if contract_key not in CONTRACTS:
        raise KeyError(f"unknown contract {contract_key!r}; known: {', '.join(CONTRACTS)}")
    contract = CONTRACTS[contract_key]
    schema = load_schema(spec_dir, contract)
    validator = make_validator(schema)
    report = Report(path, contract_key)
    raw = path.read_bytes()
    name_problem = file_name_problem(contract, path.name)
    if name_problem is not None:
        report.errors.append(name_problem)
        return report
    try:
        raw = decompress(path.name, raw)
    except (OSError, EOFError, zlib.error, zstandard.ZstdError) as error:
        report.errors.append(Problem("file", "compression", f"cannot decompress {path.name}: {error}"))
        return report
    try:
        text = decode(raw)
    except UnicodeError as error:
        report.errors.append(Problem("file", "encoding", f"not UTF-8 without a byte-order mark: {error}"))
        return report
    if contract.kind == "ndjson":
        check_ndjson(contract, validator, text, report)
        return report
    if contract.empty_body and raw == b"":
        return report
    try:
        if contract.kind == "yaml" and path.suffix != ".json":
            document = yaml.safe_load(text)
        else:
            document = parse_json(text)
    except DuplicateKeyError as error:
        report.errors.append(Problem("file", "duplicate-key", str(error)))
        return report
    except (ValueError, yaml.YAMLError) as error:
        report.errors.append(Problem("file", "json" if contract.kind == "json" else "yaml", f"cannot parse: {error}"))
        return report
    report.documents = 1
    report.errors.extend(check_document(contract, validator, document, ""))
    if contract.kind == "yaml":
        report.warnings.extend(unknown_keys(schema, schema, document, "$"))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="conform.py",
        description="Check files against a PerfSage contract.",
        epilog="Exit status: 0 all files conform, 1 a file does not, 2 usage or I/O error.",
    )
    parser.add_argument("contract", nargs="?", help="contract key; see --list")
    parser.add_argument("files", nargs="*", type=Path, help="files to check")
    parser.add_argument("--list", action="store_true", help="list the contracts and exit")
    parser.add_argument("--spec-dir", type=Path, default=SPEC_DIR, help="perfsage-spec checkout (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.list:
        for key, contract in CONTRACTS.items():
            print(f"{key:<22} {contract.id:<36} {contract.summary}")
        return 0
    if args.contract is None or not args.files:
        parser.print_usage(sys.stderr)
        print("conform.py: a contract and at least one file are required", file=sys.stderr)
        return 2
    if args.contract not in CONTRACTS:
        print(f"conform.py: unknown contract {args.contract!r}; known: {', '.join(CONTRACTS)}", file=sys.stderr)
        return 2
    status = 0
    for path in args.files:
        try:
            report = check_file(args.contract, path, args.spec_dir)
        except OSError as error:
            print(f"conform.py: cannot read {error.filename or path}: {error.strerror or error}", file=sys.stderr)
            return 2
        for warning in report.warnings:
            print(f"warn {path}: {warning}")
        if report.errors:
            status = 1
            for problem in report.errors:
                print(f"FAIL {path}: {problem}")
        else:
            print(f"ok {path} [{args.contract}]")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
