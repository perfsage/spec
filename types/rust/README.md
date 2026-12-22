# perfsage-spec (Rust)

serde types for the PerfSage shared contracts, generated from the JSON Schemas in
[perfsage/spec](https://github.com/perfsage/spec). Do not edit `src/`; run `make generate` in the
repository root.

```toml
[dependencies]
perfsage-spec = { git = "https://github.com/perfsage/spec", tag = "v0.1.0" }
```

```rust
let context: perfsage_spec::run_context::RunContext = serde_json::from_str(text)?;
```

- An optional field is `Option<T>`; an optional field that may be null is `Option<Option<T>>`
  (`None` absent, `Some(None)` null).
- Unknown properties are kept in `extra` and written back.
- The types check shape. Validate against the schema for patterns, formats and minimums.
