.PHONY: test test-python test-rust test-java typecheck generate check-generated ci

# Exact tool versions, so CI and local runs check the same thing. Bump them deliberately.
UV := uv run --python 3.12
PY := $(UV) --with 'jsonschema[format]==4.26.0' --with pyyaml==6.0.3 --with zstandard==0.26.0 --with pytest==9.0.3 --with pydantic==2.13.4
MYPY := --with mypy==2.5.0 --with types-jsonschema==4.26.0.20261220 --with types-PyYAML==6.0.12.20261220

# Schemas, fixtures, conformance checker, drift check and the pydantic round trips.
test: test-python

test-python:
	$(PY) pytest -q

test-rust:
	cd types/rust && cargo fmt --check && cargo clippy --locked --all-targets -- -D warnings && cargo test --locked

test-java:
	cd types/java && mvn -B -q test

typecheck:
	$(PY) $(MYPY) mypy --strict tools tests types/python/perfsage_spec

# Re-embed Run Context, then regenerate the Rust, Python and Java types.
generate:
	$(UV) tools/sync_schemas.py
	$(UV) tools/generate.py

# Exits non-zero when an embedded copy or a generated file is out of date.
check-generated:
	$(UV) tools/sync_schemas.py --check
	$(UV) tools/generate.py --check

ci: check-generated test-python typecheck test-rust test-java
