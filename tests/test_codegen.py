"""The committed generated types match the schemas, and the generator fails loudly on what it cannot map."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import codegen
import conform
import generate
import pytest
import sync_schemas

ROOT = Path(__file__).resolve().parent.parent


def test_generated_types_are_up_to_date() -> None:
    expected = codegen.generate(ROOT)
    stale = generate.stale_files(ROOT, expected)
    assert stale == [], "generated types are out of date; run `make generate`: " + ", ".join(map(str, stale))


def test_generated_files_live_only_in_generator_owned_directories() -> None:
    for path in codegen.generate(ROOT):
        assert any(path.is_relative_to(owned) for owned in codegen.OWNED_DIRS), path


def test_every_contract_is_mapped_to_a_type() -> None:
    assert {c.key for c in codegen.CONTRACTS} == set(conform.CONTRACTS)
    for contract in codegen.CONTRACTS:
        assert contract.schema == conform.CONTRACTS[contract.key].schema


def test_stale_files_reports_changed_missing_and_extra_files(tmp_path: Path) -> None:
    owned = codegen.OWNED_DIRS[0]
    (tmp_path / owned).mkdir(parents=True)
    (tmp_path / owned / "extra.txt").write_text("left over", encoding="utf-8")
    (tmp_path / owned / "changed.txt").write_text("old", encoding="utf-8")
    expected = {owned / "changed.txt": "new", owned / "missing.txt": "content"}
    assert sorted(generate.stale_files(tmp_path, expected)) == sorted(
        [owned / "changed.txt", owned / "missing.txt", owned / "extra.txt"]
    )
    generate.write_files(tmp_path, expected)
    assert generate.stale_files(tmp_path, expected) == []


def schema_with(**properties: Any) -> dict[str, Any]:
    return {"type": "object", "required": [], "properties": properties}


@pytest.mark.parametrize(
    ("node", "message"),
    [
        ({"anyOf": [{"type": "string"}, {"type": "integer"}]}, "anyOf"),
        ({"type": ["string", "integer"]}, "type"),
        ({"type": "array"}, "items"),
        ({"$ref": "other.json#/x"}, "$ref"),
        ({"oneOf": [{"type": "string"}, {"type": "integer"}]}, "oneOf"),
        ({"enum": []}, "enum"),
    ],
)
def test_unsupported_constructs_raise_with_their_location(node: dict[str, Any], message: str) -> None:
    contract = codegen.ContractSpec("demo", "schemas/demo.json", "demo", "Demo")
    with pytest.raises(codegen.UnsupportedSchema, match=re.escape(message)) as raised:
        codegen.build_module("demo", [(contract, schema_with(field=node))])
    assert "#/properties/field" in str(raised.value)


def test_name_collisions_raise() -> None:
    contract = codegen.ContractSpec("demo", "schemas/demo.json", "demo", "Demo")
    schema = {
        "type": "object",
        "properties": {
            "a": {"type": "object", "title": "Same", "properties": {}},
            "b": {"type": "object", "title": "Same", "properties": {"x": {"type": "string"}}},
        },
    }
    with pytest.raises(codegen.UnsupportedSchema, match="Same"):
        codegen.build_module("demo", [(contract, schema)])


def test_generator_reads_the_committed_schemas() -> None:
    for contract in codegen.CONTRACTS:
        schema = json.loads((ROOT / contract.schema).read_text(encoding="utf-8"))
        assert schema["$id"] == conform.CONTRACTS[contract.key].id


def test_embedded_run_context_copies_are_byte_identical_to_the_sync_output() -> None:
    assert sync_schemas.sync(ROOT, check=True) == [], "embedded Run Context is stale; run `make generate`"


def test_package_versions_match_the_version_file() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), version
    cargo = tomllib.loads((ROOT / "types/rust/Cargo.toml").read_text(encoding="utf-8"))
    pyproject = tomllib.loads((ROOT / "types/python/pyproject.toml").read_text(encoding="utf-8"))
    pom = ElementTree.parse(ROOT / "types/java/pom.xml").getroot()
    namespace = {"m": "http://maven.apache.org/POM/4.0.0"}
    assert cargo["package"]["version"] == version
    assert pyproject["project"]["version"] == version
    assert pom.findtext("m:version", namespaces=namespace) == version
    assert codegen.spec_version(ROOT) == version


def test_changelog_has_an_entry_for_the_version() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^## \[?{re.escape(version)}\]?", changelog, re.MULTILINE), version


@pytest.mark.parametrize("package", ["types/python", "types/rust"])
def test_packages_ship_the_root_license(package: str) -> None:
    root_license = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert (ROOT / package / "LICENSE").read_text(encoding="utf-8") == root_license


def test_rust_crate_includes_its_license() -> None:
    cargo = tomllib.loads((ROOT / "types/rust/Cargo.toml").read_text(encoding="utf-8"))
    assert "LICENSE" in cargo["package"]["include"]
    assert cargo["package"]["license"] == "MIT"


def test_python_package_declares_its_license_file() -> None:
    pyproject = tomllib.loads((ROOT / "types/python/pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["license-files"] == ["LICENSE"]


def test_python_ints_are_bounded_like_the_schema() -> None:
    from perfsage_spec.ingest import IngestRecord
    from pydantic import ValidationError

    record = {"t": 2**63 - 1, "e": 0, "l": "a", "s": True}
    assert IngestRecord.model_validate(record).t == 2**63 - 1
    with pytest.raises(ValidationError):
        IngestRecord.model_validate({**record, "t": 2**63})


def test_rust_lockfile_is_committed_in_a_format_the_oldest_supported_cargo_reads() -> None:
    lock = tomllib.loads((ROOT / "types/rust/Cargo.lock").read_text(encoding="utf-8"))
    cargo = tomllib.loads((ROOT / "types/rust/Cargo.toml").read_text(encoding="utf-8"))
    assert cargo["package"]["rust-version"] == "1.74"
    assert lock["version"] == 3, "cargo 1.74 cannot read lockfile version 4"
    assert ".cursor/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "types/rust/Cargo.lock" not in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
