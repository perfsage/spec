.PHONY: test

PY := uv run --python 3.12 --with 'jsonschema[format]' --with pyyaml --with zstandard --with pytest

test:
	$(PY) pytest -q
