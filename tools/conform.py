#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["jsonschema[format]>=4.18", "pyyaml>=6.0.1", "zstandard>=0.22"]
# ///
"""Check files against the PerfSage contracts.

    uv run perfsage-spec/tools/conform.py ingest results.ndjson.zst
    uv run perfsage-spec/tools/conform.py run-context run-context.json
    uv run perfsage-spec/tools/conform.py --list

    uv run perfsage-spec/tools/conform.py --frame ingest frame-body.ndjson

Beyond the JSON Schema (with ``date-time`` format assertion, and only true integers counting as
``integer``) it enforces the rules the schemas cannot express: strict UTF-8 without a byte-order
mark, no unpaired surrogates in strings, finite numbers, no duplicate keys (JSON or YAML),
``window.end`` not before ``window.start``, and for ingest files the NDJSON framing (file names,
gzip/zstd, no blank lines, a header only on the first line; with ``--frame``, no header at all).
Ingest files are streamed line by line. Unknown keys in ``perfsage.yaml`` are reported as
warnings. At most 100 errors are listed per file. Exit status: 0 all files conform, 1 a file
does not, 2 usage or I/O error.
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
from collections.abc import Callable, Hashable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any, Literal

import yaml
import zstandard
from jsonschema import Draft202012Validator, TypeChecker, validators
from jsonschema.exceptions import ValidationError
from jsonschema.protocols import Validator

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
SURROGATE = re.compile("[\ud800-\udfff]")
MAX_ERRORS = 100
TOO_DEEP = "nested too deeply to check (exceeds Python's recursion limit)"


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
    """What checking one file found. Only the first ``MAX_ERRORS`` errors are kept; ``suppressed`` counts the rest."""

    path: Path
    contract: str
    errors: list[Problem] = field(default_factory=list)
    warnings: list[Problem] = field(default_factory=list)
    documents: int = 0
    suppressed: int = 0

    def error(self, *problems: Problem) -> None:
        for problem in problems:
            if len(self.errors) < MAX_ERRORS:
                self.errors.append(problem)
            else:
                self.suppressed += 1


class DuplicateKeyError(ValueError):
    pass


def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError(f"duplicate key {key!r}")
        result[key] = value
    return result


class Overflow(float):
    """A JSON number too large for a 64-bit float, such as ``1e400``; its value is infinity."""


def parse_float(token: str) -> float:
    value = float(token)
    return value if math.isfinite(value) else Overflow(value)


def parse_json(text: str) -> Any:
    """Parse JSON; NaN, Infinity and overflowing numbers become floats so that their location can be reported."""
    return json.loads(text, object_pairs_hook=reject_duplicates, parse_constant=float, parse_float=parse_float)


class StrictSafeLoader(yaml.SafeLoader):
    """PyYAML's safe loader, refusing a mapping that repeats a key (merge keys ``<<`` excepted)."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Hashable, Any]:
        seen: set[Hashable] = set()
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            key = self.construct_object(key_node, deep=True)
            if isinstance(key, Hashable) and key in seen:
                raise DuplicateKeyError(f"duplicate key {key!r} at line {key_node.start_mark.line + 1}")
            if isinstance(key, Hashable):
                seen.add(key)
        return super().construct_mapping(node, deep=deep)


def is_integer(checker: TypeChecker, instance: object) -> bool:
    """Only JSON numbers written without a fraction or exponent: ``12.0`` is not an integer."""
    return isinstance(instance, int) and not isinstance(instance, bool)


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


def bad_values(node: Any, parts: tuple[str | int, ...] = ()) -> Iterator[tuple[tuple[str | int, ...], str, str]]:
    """Values no contract allows: non-finite numbers and strings (or keys) with an unpaired surrogate."""
    if isinstance(node, float) and not math.isfinite(node):
        if isinstance(node, Overflow):
            yield parts, "non-finite", "number overflows a 64-bit float"
        else:
            yield parts, "non-finite", "NaN and Infinity are not JSON numbers"
    elif isinstance(node, str):
        if SURROGATE.search(node):
            yield parts, "surrogate", "string contains an unpaired UTF-16 surrogate escape, which is not Unicode text"
    elif isinstance(node, dict):
        for key, value in node.items():
            where = (*parts, str(key))
            if isinstance(key, str) and SURROGATE.search(key):
                yield where, "surrogate", "key contains an unpaired UTF-16 surrogate escape, which is not Unicode text"
            yield from bad_values(value, where)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from bad_values(value, (*parts, index))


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


Quick = Callable[[Any], "bool | None"]
ANNOTATIONS = frozenset({"$schema", "$id", "$defs", "$comment", "title", "description", "examples", "default"})
JSON_TYPES: dict[str, Callable[[Any], bool]] = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


def unknown(_: Any) -> bool | None:
    return None


def constant(verdict: bool) -> Quick:
    return lambda _: verdict


def all_of(checks: list[Quick]) -> Quick:
    def check(value: Any) -> bool | None:
        result: bool | None = True
        for each in checks:
            verdict = each(value)
            if verdict is False:
                return False
            if verdict is None:
                result = None
        return result

    return check


def any_type(predicates: list[Callable[[Any], bool]]) -> Quick:
    return lambda value: any(predicate(value) for predicate in predicates)


def number_bound(bound: float, above: bool) -> Quick:
    def check(value: Any) -> bool | None:
        if not JSON_TYPES["number"](value):
            return True
        return bool(value >= bound) if above else bool(value <= bound)

    return check


def length_bound(bound: int, above: bool) -> Quick:
    return lambda value: not isinstance(value, str) or (len(value) >= bound if above else len(value) <= bound)


def required(names: tuple[str, ...]) -> Quick:
    return lambda value: not isinstance(value, dict) or all(name in value for name in names)


def one_of_strings(members: frozenset[str]) -> Quick:
    return lambda value: isinstance(value, str) and value in members


def properties(members: dict[str, Quick]) -> Quick:
    def check(value: Any) -> bool | None:
        if not isinstance(value, dict):
            return True
        result: bool | None = True
        for key, member in members.items():
            if key in value:
                verdict = member(value[key])
                if verdict is False:
                    return False
                if verdict is None:
                    result = None
        return result

    return check


def negation(inner: Quick) -> Quick:
    def check(value: Any) -> bool | None:
        verdict = inner(value)
        return None if verdict is None else not verdict

    return check


def conditional(condition: Quick, then: Quick, other: Quick) -> Quick:
    def check(value: Any) -> bool | None:
        verdict = condition(value)
        if verdict is None:
            return None
        return then(value) if verdict else other(value)

    return check


def compile_quick(schema: dict[str, Any]) -> Quick:
    """A fast exact check for the simple keywords that ingest records use.

    The returned function answers True (valid) or False (invalid) exactly as the schema validator
    would, or None when the schema uses a keyword it does not implement (``pattern``, ``format``,
    non-string ``const`` and the like). The checker skips the full validator only on True, so
    error messages always come from the validator.
    """
    definitions = schema.get("$defs", {})
    compiled: dict[str, Quick] = {}

    def reference(name: str) -> Quick:
        def check(value: Any) -> bool | None:
            if name not in compiled:
                compiled[name] = unknown
                compiled[name] = build(definitions[name]) if name in definitions else unknown
            return compiled[name](value)

        return check

    def build(node: Any) -> Quick:
        if isinstance(node, bool):
            return constant(node)
        if not isinstance(node, dict):
            return unknown
        checks: list[Quick] = []
        for key, value in node.items():
            if key in ANNOTATIONS or key in ("then", "else"):
                continue
            if key == "type":
                names = [value] if isinstance(value, str) else value
                if not isinstance(names, list) or any(name not in JSON_TYPES for name in names):
                    return unknown
                predicates = [JSON_TYPES[name] for name in names]
                checks.append(predicates[0] if len(predicates) == 1 else any_type(predicates))
            elif key in ("minimum", "maximum") and isinstance(value, (int, float)) and not isinstance(value, bool):
                checks.append(number_bound(value, above=key == "minimum"))
            elif key in ("minLength", "maxLength") and isinstance(value, int):
                checks.append(length_bound(value, above=key == "minLength"))
            elif key == "required" and isinstance(value, list):
                checks.append(required(tuple(value)))
            elif key == "properties" and isinstance(value, dict):
                checks.append(properties({name: build(member) for name, member in value.items()}))
            elif key == "not":
                checks.append(negation(build(value)))
            elif key == "const" and isinstance(value, str):
                checks.append(one_of_strings(frozenset([value])))
            elif key == "enum" and isinstance(value, list) and all(isinstance(m, str) for m in value):
                checks.append(one_of_strings(frozenset(value)))
            elif key == "$ref" and isinstance(value, str) and value.startswith("#/$defs/"):
                checks.append(reference(value.removeprefix("#/$defs/")))
            elif key == "if":
                checks.append(conditional(build(value), build(node.get("then", True)), build(node.get("else", True))))
            else:
                return unknown
        return all_of(checks)

    return build(schema)


def schema_problems(validator: Validator, document: Any, prefix: str) -> list[Problem]:
    problems: list[Problem] = []
    for error in validator.iter_errors(document):
        missing = error.message.split("'")[1] if error.validator == "required" else None
        problems.append(Problem(prefix + json_path(tuple(error.absolute_path)), str(error.validator), error.message, missing))
    return problems


def check_document(
    contract: Contract, validator: Validator, quick: Quick, document: Any, prefix: str
) -> list[Problem]:
    """Schema and rule problems of one parsed document; *prefix* locates it in its file."""
    try:
        return document_problems(contract, validator, quick, document, prefix)
    except RecursionError:
        return [Problem(prefix.removesuffix(": ") or "file", "json", TOO_DEEP)]


def document_problems(
    contract: Contract, validator: Validator, quick: Quick, document: Any, prefix: str
) -> list[Problem]:
    bad = list(bad_values(document))
    if bad:
        return [Problem(prefix + json_path(parts), keyword, message) for parts, keyword, message in bad]
    problems = [] if quick(document) is True else schema_problems(validator, document, prefix)
    if problems:
        return problems
    if contract.run_context_at is not None:
        problems.extend(window_problems(document, contract.run_context_at))
    if contract.kind == "ndjson" and isinstance(document, dict) and "schema" in document:
        problems.extend(window_problems(document, "$.run"))
    return [Problem(prefix + p.location, p.keyword, p.message, p.missing) for p in problems]


def open_ingest(path: Path) -> io.BufferedIOBase:
    """The decompressed bytes of an ingest file as a buffered stream; nothing is read yet."""
    if path.name.endswith(".gz"):
        return gzip.open(path, "rb")
    if path.name.endswith(".zst"):
        reader = zstandard.ZstdDecompressor().stream_reader(path.open("rb"), read_across_frames=True, closefd=True)
        return io.BufferedReader(reader)
    return path.open("rb")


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


extend_validator: Callable[..., type[Validator]] = validators.extend
StrictValidator = extend_validator(
    Draft202012Validator, type_checker=Draft202012Validator.TYPE_CHECKER.redefine("integer", is_integer)
)


def make_validator(schema: dict[str, Any]) -> Validator:
    if "date-time" not in Draft202012Validator.FORMAT_CHECKER.checkers:
        raise RuntimeError("date-time format assertion is unavailable: install jsonschema[format]")
    return StrictValidator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def check_ndjson(
    contract: Contract, validator: Validator, quick: Quick, stream: io.BufferedIOBase, report: Report, frame: bool
) -> None:
    """Check an ingest stream line by line, so memory does not grow with the file."""
    records = 0
    for number, raw_line in enumerate(stream, start=1):
        if number == 1 and raw_line.startswith(b"\xef\xbb\xbf"):
            report.error(Problem("file", "encoding", "not UTF-8 without a byte-order mark: starts with a UTF-8 byte-order mark"))
            return
        try:
            line = raw_line.decode("utf-8").removesuffix("\n").removesuffix("\r")
        except UnicodeDecodeError as error:
            report.error(Problem("file", "encoding", f"line {number}: not UTF-8: {error}"))
            return
        where = f"line {number}"
        if line.strip() == "":
            report.error(Problem(where, "blank-line", "blank lines are not allowed"))
            continue
        try:
            document = parse_json(line)
        except DuplicateKeyError as error:
            report.error(Problem(where, "duplicate-key", str(error)))
            continue
        except RecursionError:
            report.error(Problem(where, "json", TOO_DEEP))
            continue
        except ValueError as error:
            report.error(Problem(where, "json", f"not a JSON value: {error}"))
            continue
        report.documents += 1
        if isinstance(document, dict) and "schema" in document:
            if frame:
                message = "live-run frames carry ingest records only; the Run Context is posted to POST /api/live/runs"
                report.error(Problem(where, "frame-header", message))
                continue
            if number > 1:
                report.error(Problem(where, "header-position", "only the first line may be a header"))
        else:
            records += 1
        report.error(*check_document(contract, validator, quick, document, f"{where}: "))
    if records == 0:
        report.warnings.append(Problem("file", "no-records", "the file contains no request records"))


def check_file(contract_key: str, path: Path, spec_dir: Path = SPEC_DIR, *, frame: bool = False) -> Report:
    """Check one file.

    Raises KeyError for an unknown contract, ValueError for *frame* on a contract other than
    ingest, and OSError when a file cannot be read.
    """
    if contract_key not in CONTRACTS:
        raise KeyError(f"unknown contract {contract_key!r}; known: {', '.join(CONTRACTS)}")
    contract = CONTRACTS[contract_key]
    if frame and contract.kind != "ndjson":
        raise ValueError(f"frame mode applies to the ingest contract only, not {contract_key!r}")
    schema = load_schema(spec_dir, contract)
    validator = make_validator(schema)
    quick = compile_quick(schema)
    report = Report(path, contract_key)
    name_problem = file_name_problem(contract, path.name)
    if name_problem is not None:
        report.error(name_problem)
        return report
    if contract.kind == "ndjson":
        compressed = path.name.endswith((".gz", ".zst"))
        with open_ingest(path) as stream:
            try:
                check_ndjson(contract, validator, quick, stream, report, frame)
            except (EOFError, zlib.error, zstandard.ZstdError, gzip.BadGzipFile) as error:
                report.error(Problem("file", "compression", f"cannot decompress {path.name}: {error}"))
            except OSError as error:
                if not compressed:
                    raise
                report.error(Problem("file", "compression", f"cannot decompress {path.name}: {error}"))
        return report
    raw = path.read_bytes()
    try:
        text = decode(raw)
    except UnicodeError as error:
        report.error(Problem("file", "encoding", f"not UTF-8 without a byte-order mark: {error}"))
        return report
    if contract.empty_body and raw == b"":
        return report
    try:
        if contract.kind == "yaml" and path.suffix != ".json":
            document = yaml.load(text, Loader=StrictSafeLoader)
        else:
            document = parse_json(text)
    except DuplicateKeyError as error:
        report.error(Problem("file", "duplicate-key", str(error)))
        return report
    except RecursionError:
        report.error(Problem("file", "json" if contract.kind == "json" else "yaml", TOO_DEEP))
        return report
    except (ValueError, yaml.YAMLError) as error:
        report.error(Problem("file", "json" if contract.kind == "json" else "yaml", f"cannot parse: {error}"))
        return report
    report.documents = 1
    report.error(*check_document(contract, validator, quick, document, ""))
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
    parser.add_argument(
        "--frame", action="store_true", help="ingest only: check live-run frame bodies, which carry no header line"
    )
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
    if args.frame and CONTRACTS[args.contract].kind != "ndjson":
        print(f"conform.py: --frame applies to the ingest contract only, not {args.contract!r}", file=sys.stderr)
        return 2
    status = 0
    for path in args.files:
        try:
            report = check_file(args.contract, path, args.spec_dir, frame=args.frame)
        except OSError as error:
            print(f"conform.py: cannot read {error.filename or path}: {error.strerror or error}", file=sys.stderr)
            return 2
        for warning in report.warnings:
            print(f"warn {path}: {warning}")
        if report.errors:
            status = 1
            for problem in report.errors:
                print(f"FAIL {path}: {problem}")
            if report.suppressed:
                print(f"FAIL {path}: +{report.suppressed} more problems")
        else:
            print(f"ok {path} [{args.contract}]")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
