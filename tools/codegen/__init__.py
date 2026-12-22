"""Generate Rust, pydantic and Java types from the contract schemas.

``generate(root)`` returns every generated file as {path relative to root: content}. The output
depends only on the schemas and ``VERSION``; nothing is read from the environment.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import java, python, rust
from .model import ContractSpec, Module, UnsupportedSchema, build_module

__all__ = ["CONTRACTS", "OWNED_DIRS", "ContractSpec", "UnsupportedSchema", "build_module", "generate"]

RUN_CONTEXT = (("run_context", "run_context", "RunContext"),)

CONTRACTS: list[ContractSpec] = [
    ContractSpec("run-context", "schemas/run-context/1.0.schema.json", "run_context", "RunContext"),
    ContractSpec("perfsage-yaml", "schemas/perfsage-yaml/0.1.schema.json", "perfsage_yaml", "PerfsageYaml"),
    ContractSpec(
        "signalpilot-analysis", "schemas/signalpilot-analysis/1.0.schema.json", "signalpilot_analysis", "SignalPilotAnalysis"
    ),
    ContractSpec("ingest", "schemas/ingest/0.schema.json", "ingest", "IngestLine", RUN_CONTEXT),
    ContractSpec("live-run-created", "schemas/live-run-created/0.schema.json", "live", "RunCreated"),
    ContractSpec("live-frame-ack", "schemas/live-frame-ack/0.schema.json", "live", "FrameAck"),
    ContractSpec("live-run-finished", "schemas/live-run-finished/0.schema.json", "live", "RunFinished"),
    ContractSpec("loadtest-start", "schemas/loadtest-start/0.schema.json", "loadtest", "StartRequest", RUN_CONTEXT),
    ContractSpec("loadtest-end", "schemas/loadtest-end/0.schema.json", "loadtest", "EndRequest"),
    ContractSpec("loadtest-started", "schemas/loadtest-started/0.schema.json", "loadtest", "RunStarted"),
    ContractSpec("loadtest-ended", "schemas/loadtest-ended/0.schema.json", "loadtest", "RunEnded"),
    ContractSpec("loadtest-status", "schemas/loadtest-status/0.schema.json", "loadtest", "RunStatus"),
]

TITLES = {
    "run_context": "Run Context (`perfsage.run-context/1.0`).",
    "perfsage_yaml": "Project file `perfsage.yaml` (version 0.1).",
    "signalpilot_analysis": "SignalPilot analysis envelope (`perfsage.signalpilot.analysis/1.0`).",
    "ingest": "Ingest NDJSON lines (`perfsage.ingest/0`).",
    "live": "Reveal live-run responses (wire protocols v0, section 2).",
    "loadtest": "SignalPilot load-test mode requests and responses (wire protocols v0, section 3).",
}

RUST_DIR = Path("types/rust/src")
PYTHON_DIR = Path("types/python/perfsage_spec")
JAVA_DIR = Path("types/java/src/main/java")
OWNED_DIRS: tuple[Path, ...] = (RUST_DIR, PYTHON_DIR, JAVA_DIR)


def read_schema(root: Path, contract: ContractSpec) -> dict[str, Any]:
    path = root / contract.schema
    schema = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(schema, dict):
        raise UnsupportedSchema(f"{contract.schema}: the schema must be a JSON object")
    return schema


def build_modules(root: Path) -> list[tuple[Module, str]]:
    grouped: dict[str, list[tuple[ContractSpec, dict[str, Any]]]] = {}
    for contract in CONTRACTS:
        grouped.setdefault(contract.module, []).append((contract, read_schema(root, contract)))
    missing = sorted(set(grouped) - set(TITLES))
    if missing:
        raise UnsupportedSchema(f"module {missing[0]} has no title in codegen.TITLES")
    return [(build_module(name, contracts), TITLES[name]) for name, contracts in grouped.items()]


def spec_version(root: Path) -> str:
    """The release in ``VERSION``; it must be a plain ``MAJOR.MINOR.PATCH``."""
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError(f"{root / 'VERSION'}: expected MAJOR.MINOR.PATCH, got {version!r}")
    return version


def generate(root: Path) -> dict[Path, str]:
    version = spec_version(root)
    modules = build_modules(root)
    files: dict[Path, str] = {}
    files.update(rust.emit(modules, version, RUST_DIR))
    files.update(python.emit(modules, version, PYTHON_DIR))
    files.update(java.emit(modules, version, JAVA_DIR))
    return files
