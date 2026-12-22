//! Every valid fixture round-trips through the generated types; shape errors are rejected.

use perfsage_spec::{ingest, live, loadtest, perfsage_yaml, run_context, signalpilot_analysis};
use serde::de::DeserializeOwned;
use serde::Serialize;
use serde_json::Value;
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

type RoundTrip = fn(&str) -> Result<Value, String>;

fn through<T: DeserializeOwned + Serialize>(text: &str) -> Result<Value, String> {
    let typed: T = serde_json::from_str(text).map_err(|e| e.to_string())?;
    serde_json::to_value(&typed).map_err(|e| e.to_string())
}

const CONTRACTS: &[(&str, RoundTrip)] = &[
    ("run-context", through::<run_context::RunContext>),
    ("perfsage-yaml", through::<perfsage_yaml::PerfsageYaml>),
    (
        "signalpilot-analysis",
        through::<signalpilot_analysis::SignalPilotAnalysis>,
    ),
    ("ingest", through::<ingest::IngestLine>),
    ("live-run-created", through::<live::RunCreated>),
    ("live-frame-ack", through::<live::FrameAck>),
    ("live-run-finished", through::<live::RunFinished>),
    ("loadtest-start", through::<loadtest::StartRequest>),
    ("loadtest-end", through::<loadtest::EndRequest>),
    ("loadtest-started", through::<loadtest::RunStarted>),
    ("loadtest-ended", through::<loadtest::RunEnded>),
    ("loadtest-status", through::<loadtest::RunStatus>),
];

fn examples() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../examples")
}

fn round_trip(contract: &str) -> RoundTrip {
    CONTRACTS
        .iter()
        .find(|(key, _)| *key == contract)
        .map(|(_, f)| *f)
        .unwrap_or_else(|| panic!("no generated type for contract {contract}"))
}

/// The JSON documents in a fixture: one per line for NDJSON, none for an empty body.
fn documents(path: &Path) -> Vec<String> {
    let text =
        fs::read_to_string(path).unwrap_or_else(|e| panic!("cannot read {}: {e}", path.display()));
    match path.extension().and_then(|e| e.to_str()) {
        Some("ndjson") => text
            .lines()
            .map(|l| l.trim_end_matches('\r').to_string())
            .collect(),
        _ if text.is_empty() => Vec::new(),
        _ => vec![text],
    }
}

/// JSON equality where numbers compare by value, so 100 equals 100.0.
fn same(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Number(x), Value::Number(y)) => x == y || x.as_f64() == y.as_f64(),
        (Value::Array(x), Value::Array(y)) => {
            x.len() == y.len() && x.iter().zip(y).all(|(p, q)| same(p, q))
        }
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len() && x.iter().all(|(k, v)| y.get(k).is_some_and(|w| same(v, w)))
        }
        _ => a == b,
    }
}

fn sorted_dir(path: &Path) -> Vec<PathBuf> {
    let mut entries: Vec<PathBuf> = fs::read_dir(path)
        .unwrap_or_else(|e| panic!("cannot list {}: {e}", path.display()))
        .map(|entry| entry.expect("directory entry").path())
        .collect();
    entries.sort();
    entries
}

#[test]
fn every_contract_has_a_type() {
    let dirs: BTreeSet<String> = sorted_dir(&examples())
        .iter()
        .filter(|p| p.is_dir())
        .map(|p| p.file_name().unwrap().to_string_lossy().into_owned())
        .collect();
    let mapped: BTreeSet<String> = CONTRACTS.iter().map(|(key, _)| key.to_string()).collect();
    assert_eq!(dirs, mapped);
}

#[test]
fn valid_fixtures_round_trip() {
    let mut checked = 0;
    let mut failures = Vec::new();
    for dir in sorted_dir(&examples()).into_iter().filter(|p| p.is_dir()) {
        let contract = dir.file_name().unwrap().to_string_lossy().into_owned();
        let convert = round_trip(&contract);
        for path in sorted_dir(&dir.join("valid")) {
            if !matches!(
                path.extension().and_then(|e| e.to_str()),
                Some("json" | "ndjson")
            ) {
                continue;
            }
            for text in documents(&path) {
                let original: Value = serde_json::from_str(&text).expect("fixture is JSON");
                checked += 1;
                match convert(&text) {
                    Ok(output) if same(&output, &original) => {}
                    Ok(output) => failures.push(format!("{}: changed to {output}", path.display())),
                    Err(error) => failures.push(format!("{}: {error}", path.display())),
                }
            }
        }
    }
    assert!(failures.is_empty(), "{}", failures.join("\n"));
    assert!(checked > 40, "only {checked} documents checked");
}

#[test]
fn shape_errors_are_rejected() {
    let list: Value = serde_json::from_str(
        &fs::read_to_string(examples().join("../types/rejected-fixtures.json")).unwrap(),
    )
    .expect("rejected-fixtures.json is JSON");
    let fixtures = list["fixtures"].as_array().expect("fixtures is an array");
    assert!(!fixtures.is_empty());
    for fixture in fixtures {
        let relative = fixture.as_str().expect("fixture path is a string");
        let convert = round_trip(relative.split('/').next().unwrap());
        let docs = documents(&examples().join(relative));
        assert!(
            docs.iter().any(|text| convert(text).is_err()),
            "{relative} parsed without error"
        );
    }
}

#[test]
fn absent_and_null_stay_distinct() {
    let running: run_context::Window =
        serde_json::from_str(r#"{"start":"2026-12-22T14:00:00Z","end":null}"#).unwrap();
    assert_eq!(running.end, Some(None));
    let open: run_context::Window =
        serde_json::from_str(r#"{"start":"2026-12-22T14:00:00Z"}"#).unwrap();
    assert_eq!(open.end, None);
    assert_eq!(
        serde_json::to_string(&open).unwrap(),
        r#"{"start":"2026-12-22T14:00:00Z"}"#
    );
}

#[test]
fn null_is_rejected_where_the_contract_says_omit() {
    let error = serde_json::from_str::<run_context::RunContext>(
        r#"{"schema":"perfsage.run-context/1.0","run_id":"r","project":"p","scenario":null}"#,
    )
    .unwrap_err();
    assert!(error.to_string().contains("invalid type: null"), "{error}");
}

#[test]
fn ingest_lines_are_told_apart_by_the_schema_key() {
    let header: ingest::IngestLine =
        serde_json::from_str(r#"{"schema":"perfsage.ingest/0"}"#).unwrap();
    assert!(matches!(header, ingest::IngestLine::IngestHeader(_)));
    let record: ingest::IngestLine =
        serde_json::from_str(r#"{"t":1,"e":2,"l":"a","s":true}"#).unwrap();
    assert!(matches!(record, ingest::IngestLine::IngestRecord(ref r) if r.t == 1 && r.s));
}

#[test]
fn project_file_version_keeps_its_json_type() {
    for text in [
        r#"{"version":0.1,"project":"p"}"#,
        r#"{"version":"0.1","project":"p"}"#,
    ] {
        let project: perfsage_yaml::PerfsageYaml = serde_json::from_str(text).unwrap();
        assert_eq!(serde_json::to_string(&project).unwrap(), text);
    }
    assert!(serde_json::from_str::<perfsage_yaml::PerfsageYaml>(
        r#"{"version":"0.2","project":"p"}"#
    )
    .is_err());
}

#[test]
fn spec_version_matches_the_repository() {
    let version = fs::read_to_string(examples().join("../VERSION")).unwrap();
    assert_eq!(perfsage_spec::SPEC_VERSION, version.trim());
    assert_eq!(env!("CARGO_PKG_VERSION"), version.trim());
}
