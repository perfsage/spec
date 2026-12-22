.PHONY: test

test:
	uv run --python 3.12 --with jsonschema --with pyyaml --with pytest pytest -q
