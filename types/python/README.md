# perfsage-spec (Python)

pydantic v2 types for the PerfSage shared contracts, generated from the JSON Schemas in
[perfsage/spec](https://github.com/perfsage/spec). Do not edit `perfsage_spec/`; run
`make generate` in the repository root.

```bash
pip install "perfsage-spec @ git+https://github.com/perfsage/spec@v0.1.0#subdirectory=types/python"
```

```python
from perfsage_spec.run_context import RunContext

context = RunContext.model_validate_json(text)
payload = context.to_wire()  # wire names, only the fields that were set, unknown keys kept
```

- Models are strict: `"1"` is not a number and `"no"` is not a boolean.
- `null` is rejected for optional fields the contract says to omit; `to_wire()` and `to_json()`
  never write it for them.
- Fields whose wire name is reserved by pydantic get a trailing underscore (`schema_`); the JSON
  name is unchanged.
- The types check shape. Validate against the schema for patterns, formats and minimums.
