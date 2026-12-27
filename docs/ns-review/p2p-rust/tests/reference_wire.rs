//! Reproduce public reference serialization from fixed source, entirely
//! generated test values. This is NOT a supported production crypto mode.
use base64::{Engine, engine::general_purpose::STANDARD};
use ns01_offline_p2p::{
    Candidate, ShapeWindow,
    diagnostic::{Stage, classify_callback},
};
use openssl::{
    ec::{EcGroup, EcKey},
    nid::Nid,
    pkey::PKey,
    symm::{Cipher, encrypt},
};
use serde::Serialize;
use zeroize::Zeroizing;

fn pubkey() -> Vec<u8> {
    PKey::from_ec_key(
        EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap(),
    )
    .unwrap()
    .public_key_to_der()
    .unwrap()
}
fn fixture_ciphertext(plaintext: &[u8]) -> String {
    // Reproduce only public reference encoding shape using synthetic key+IV.
    // The deliberately unauthenticated legacy format is never accepted.
    STANDARD.encode(
        encrypt(
            Cipher::aes_256_ctr(),
            &[7u8; 32],
            Some(b"0102030405060708"),
            plaintext,
        )
        .unwrap(),
    )
}
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct PublicReference {
    id: String,
    ssid: String,
    psk: String,
    mac: String,
    port: i32,
    key: String,
    cat_share: i32,
}
fn full_fixture(version: i32) -> Vec<u8> {
    serde_json::to_vec(&PublicReference {
        id: "a1b2".to_owned(),
        ssid: fixture_ciphertext(&[b'A'; 32]),
        psk: fixture_ciphertext(&[b'B'; 63]),
        mac: fixture_ciphertext(b"02:00:00:00:00:00"),
        port: 1234,
        key: STANDARD.encode(pubkey()),
        cat_share: version,
    })
    .unwrap()
}
#[test]
fn both_public_reference_shapes_classify_full_json() {
    // cattysend's reference catShare=1; CatShare's source uses build version
    // code; use a synthetic positive version to exercise that wire field.
    for version in [1, 42] {
        let full = full_fixture(version);
        let local = pubkey();
        assert!(full.len() > 247 && full.len() < 512);
        assert_eq!(
            ShapeWindow::new(true, local.clone()).classify(Zeroizing::new(full.clone())),
            Candidate::ShapeOnlyRejected
        );
        let r = classify_callback(Zeroizing::new(full), &local);
        assert_eq!(r.stage, Stage::JsonObjectReferenceShape);
    }
}
#[test]
fn first_prepare_fragment_vs_full_value_are_distinguishable() {
    let full = full_fixture(1);
    let local = pubkey();
    for mtu in [23usize, 64, 128, 185, 247, 512] {
        // ATT prepare overhead 5 bytes. This simulates contiguous chunks only,
        // not a live Bluetooth client or acceptance.
        let chunks: Vec<&[u8]> = full.chunks(mtu - 5).collect();
        // In BlueZ 5.85, a prepare-authorize callback has no value.
        let r = classify_callback(Zeroizing::new(Vec::new()), &local);
        assert_eq!(r.stage, Stage::TooLargeOrEmpty);
        if chunks.len() > 1 {
            assert_eq!(
                ShapeWindow::new(true, local.clone()).classify(Zeroizing::new(chunks[0].to_vec())),
                Candidate::FormatRejected
            );
            let r = classify_callback(Zeroizing::new(chunks[0].to_vec()), &local);
            assert!(matches!(
                r.stage,
                Stage::JsonIncomplete | Stage::JsonMalformed
            ));
        }
        // Model stack-internal contiguous aggregation, not application-level
        // storage of real secrets or authorization to receive files.
        let assembled = chunks.concat();
        assert_eq!(assembled, full);
        assert_eq!(
            classify_callback(Zeroizing::new(assembled), &local).stage,
            Stage::JsonObjectReferenceShape
        );
    }
}
