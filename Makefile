.PHONY: test test-python test-rust test-java typecheck generate check-generated ci

UV := uv run --python 3.12
PY := $(UV) --with 'jsonschema[format]' --with pyyaml --with zstandard --with pytest --with 'pydantic>=2.7'

# Schemas, fixtures, conformance checker, drift check and the pydantic round trips.
test: test-python

test-python:
	$(PY) pytest -q

test-rust:
	cd types/rust && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test

test-java:
	cd types/java && mvn -B -q test

typecheck:
	$(PY) --with mypy --with types-jsonschema --with types-PyYAML mypy --strict tools tests types/python/perfsage_spec

# Re-embed Run Context, then regenerate the Rust, Python and Java types.
generate:
	$(UV) tools/sync_schemas.py
	$(UV) tools/generate.py

# Exits non-zero when an embedded copy or a generated file is out of date.
check-generated:
	$(UV) tools/sync_schemas.py --check
	$(UV) tools/generate.py --check

ci: check-generated test-python typecheck test-rust test-java
