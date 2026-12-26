use base64::{Engine, engine::general_purpose::STANDARD};
use openssl::{
    ec::{EcGroup, EcKey},
    nid::Nid,
    pkey::PKey,
};
use std::{
    io::Write,
    process::{Command, Stdio},
};
fn pubkey() -> Vec<u8> {
    let key = PKey::from_ec_key(
        EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap(),
    )
    .unwrap();
    key.public_key_to_der().unwrap()
}
fn frame(payload: &[u8], local: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&(local.len() as u16).to_be_bytes());
    out.extend_from_slice(&(payload.len() as u16).to_be_bytes());
    out.extend_from_slice(local);
    out.extend_from_slice(payload);
    out
}
fn run(flag: bool, input: &[u8]) -> serde_json::Value {
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_ns01-shape"));
    cmd.env_clear()
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    if flag {
        cmd.arg("--authorized-shape-window");
    }
    let mut child = cmd.spawn().unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let _ = stdin.write_all(input);
    drop(stdin);
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success());
    assert!(out.stderr.is_empty());
    let decoded: serde_json::Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(decoded.as_object().unwrap().len(), 5);
    decoded
}
#[test]
fn default_no_parse() {
    let o = run(false, b"PRIVATE_FIXTURE_MUST_NOT_ECHO");
    assert_eq!(o["result"], "Unarmed");
    assert_eq!(o["unknown_fields"], false);
}
#[test]
fn exact_frame_candidate_and_unknown() {
    let pubkey = STANDARD.encode(pubkey());
    let local = super_pubkey();
    let p = format!(
        r#"{{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1234,"key":"{}","fixture-extension":"do-not-echo"}}"#,
        pubkey
    );
    let o = run(true, &frame(p.as_bytes(), &local));
    assert_eq!(o["result"], "FormatRejected");
    assert_eq!(o["unknown_fields"], true);
    assert_eq!(o["public_key_valid"], true);
    assert_eq!(o["ciphertext_shape"], true);
}
fn super_pubkey() -> Vec<u8> {
    pubkey()
}
#[test]
fn malformed_and_extra_frames() {
    let local = pubkey();
    let mut input = frame(b"{}", &local);
    input.push(1);
    assert_eq!(run(true, &input)["result"], "FormatRejected");
    assert_eq!(run(true, &[0, 129, 0, 1])["result"], "FormatRejected");
    assert_eq!(run(true, &[0, 1, 16, 1])["result"], "FormatRejected");
    assert_eq!(run(true, &[0, 1])["result"], "FormatRejected");
}
