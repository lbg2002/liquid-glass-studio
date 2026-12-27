//! Read only anonymous receiver STATUS shape, no network, no key value output.
use ns01_offline_p2p::outbound_reference::{StatusKey, StatusShape, inspect_status_report};
use std::io::Read;
use zeroize::Zeroizing;
fn main() {
    if std::env::args().collect::<Vec<_>>().get(1..)
        != Some(&["--explicit-one-status-shape-only".to_owned()])
    {
        eprintln!("Dry run: no input read");
        return;
    }
    let mut b = Zeroizing::new(Vec::new());
    if std::io::stdin().take(4097).read_to_end(&mut b).is_err() {
        std::process::exit(2)
    }
    let r = inspect_status_report(b);
    let shape = match r.shape {
        StatusShape::InvalidOrUnknown => "INVALID_OR_UNKNOWN",
        StatusShape::NotReady => "NOT_READY",
        StatusShape::EmptyOrAbsentKey => "EMPTY_OR_ABSENT_KEY",
        StatusShape::UnrecognizedKey => "UNRECOGNIZED_KEY",
        StatusShape::KnownReferenceCandidate => "KNOWN_REFERENCE_CANDIDATE",
    };
    let key = match r.key {
        StatusKey::Unknown => "UNKNOWN",
        StatusKey::AbsentOrNull => "ABSENT_OR_NULL",
        StatusKey::Empty => "EMPTY",
        StatusKey::P256Spki => "P256_SPKI",
        StatusKey::Unrecognized => "UNRECOGNIZED",
    };
    println!(
        "{}",
        serde_json::json!({"STATUS_SHAPE":shape,"SCHEMA_KNOWN":r.known_schema,"STATE_READY":r.ready,"PUBLIC_KEY_SHAPE":key,"MAC_SHAPE_VALID":r.mac_shape_valid})
    );
}
