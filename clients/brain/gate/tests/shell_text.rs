//! The lines of `fixtures/shell_text_cases.json` get the verdict they get in
//! Python (tests/test_gate_shell_text.py). They are read as text, never run.

use freefall_gate::{Action, Platform, Rules, dangerous_text, normalize_for_deny};
use serde_json::Value;

fn cases() -> Value {
    serde_json::from_str(include_str!("fixtures/shell_text_cases.json")).unwrap()
}

fn refused(text: &str) -> bool {
    Rules::new(Platform::Linux)
        .text_rules(text)
        .is_some_and(|v| v.action == Action::Deny)
}

#[test]
fn deleting_everything_and_running_a_download_are_refused() {
    let all = cases();
    let bad: Vec<_> = all["deny"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|t| !refused(t.as_str().unwrap()))
        .collect();
    assert!(bad.is_empty(), "{bad:#?}");
}

#[test]
fn ordinary_work_is_not_refused() {
    let all = cases();
    let bad: Vec<_> = all["allow"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|t| refused(t.as_str().unwrap()))
        .collect();
    assert!(bad.is_empty(), "{bad:#?}");
}

#[test]
fn mixed_lines_get_pythons_verdict() {
    let all = cases();
    let lines = all["mixed"].as_array().unwrap();
    let bad: Vec<_> = lines
        .iter()
        .filter(|c| dangerous_text(&normalize_for_deny(c[0].as_str().unwrap())) != (c[1] == 1))
        .collect();
    assert!(bad.is_empty(), "{bad:#?}");
    assert!(lines.len() >= 1_000);
}
