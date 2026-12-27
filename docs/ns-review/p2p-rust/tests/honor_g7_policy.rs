//! Independent G7 policy fixtures. All values are synthetic.
use ns01_offline_p2p::mta_reference::{
    AuthDecode, AuthGattWindow, is_exact_honor_g7, valid_frequency,
};
use serde_json::{Value, json};
use zeroize::Zeroizing;
fn fixture() -> Value {
    json!({"id":"fixture-id","mac":"02:13:24:35:46:57","port":43512,"freq":5180,
        "ssid":"DIRECT-Synthetic","psk":"AbCd1234","key":""})
}
fn wire(v: &Value) -> Zeroizing<Vec<u8>> {
    Zeroizing::new(v.to_string().into_bytes())
}
#[test]
fn selected_dialect_no_fallback() {
    let v = fixture();
    assert!(is_exact_honor_g7(&wire(&v)));
    assert!(matches!(
        AuthGattWindow::begin(true)
            .unwrap()
            .decode_honor_g7(false, true, wire(&v)),
        Err(AuthDecode::Unarmed)
    ));
    assert!(matches!(
        AuthGattWindow::begin(true)
            .unwrap()
            .decode_honor_g7(true, false, wire(&v)),
        Err(AuthDecode::Unarmed)
    ));
    let p = AuthGattWindow::begin(true)
        .unwrap()
        .decode_honor_g7(true, true, wire(&v))
        .unwrap();
    assert_eq!(p.psk(), "AbCd1234");
    assert_eq!(p.frequency(), Some(5180));
    for name in ["id", "mac", "port", "freq", "ssid", "psk", "key"] {
        let mut v = fixture();
        v.as_object_mut().unwrap().remove(name);
        assert!(!is_exact_honor_g7(&wire(&v)));
        let raw = fixture()
            .to_string()
            .replacen('{', &format!("{{\"{name}\":null,"), 1);
        assert!(!is_exact_honor_g7(raw.as_bytes()));
    }
    for key in [
        json!(null),
        json!({}),
        json!([]),
        json!(1),
        json!(" "),
        json!("invalid"),
        json!("MFkwEwYH"),
    ] {
        let mut v = fixture();
        v["key"] = key;
        assert!(!is_exact_honor_g7(&wire(&v)));
        assert!(
            AuthGattWindow::begin(true)
                .unwrap()
                .decode_honor_g7(true, true, wire(&v))
                .is_err()
        );
    }
    let mut v = fixture();
    v["catShare"] = json!(1);
    assert!(!is_exact_honor_g7(&wire(&v)));
}
#[test]
fn exact_bounds_wrong_mac_and_freq() {
    for (k, value) in [
        ("mac", json!("+2:13:24:35:46:57")),
        ("mac", json!("01:13:24:35:46:57")),
        ("mac", json!("02:00:00:00:00:00")),
        ("mac", json!("ff:ff:ff:ff:ff:ff")),
        ("psk", json!("short")),
        ("psk", json!("G".repeat(64))),
        ("ssid", json!("DIRECT-\nfixture")),
        ("ssid", json!("DIRECT-".to_owned() + &"a".repeat(32))),
        ("port", json!(0)),
        ("freq", json!(5000)),
        ("freq", json!(5185)),
        ("freq", json!(5330)),
    ] {
        let mut v = fixture();
        v[k] = value;
        assert!(
            AuthGattWindow::begin(true)
                .unwrap()
                .decode_honor_g7(true, true, wire(&v))
                .is_err(),
            "fixture accepted invalid {k}"
        );
    }
    for f in [
        2412, 2437, 2462, 2484, 5180, 5200, 5320, 5500, 5720, 5745, 5825, 5885,
    ] {
        assert!(valid_frequency(f), "fixture missing valid frequency");
    }
    for f in [
        0, 2411, 2413, 2480, 2485, 5000, 5181, 5185, 5330, 5470, 5725, 5900, 5930, 5935, 5955,
        5960, 7115, 7120,
    ] {
        assert!(!valid_frequency(f), "fixture admitted invalid frequency");
    }
}

#[test]
fn opaque_optional_id_and_equivalent_mac_variants() {
    for id in [
        json!(""),
        json!("opaque\u{0000}identifier"),
        json!("x".repeat(300)),
    ] {
        for mac in ["02:AB:24:35:46:57", "02-AB-24-35-46-57", "02AB24354657"] {
            let mut v = fixture();
            v["id"] = id.clone();
            v["mac"] = json!(mac);
            let p = AuthGattWindow::begin(true)
                .unwrap()
                .decode_honor_g7(true, true, wire(&v))
                .unwrap();
            assert_eq!(p.mac(), "02:ab:24:35:46:57");
            assert_eq!(p.psk(), "AbCd1234");
        }
    }
    for id in [json!(null), json!(1), json!({}), json!("x".repeat(1025))] {
        let mut v = fixture();
        v["id"] = id;
        assert!(matches!(
            AuthGattWindow::begin(true)
                .unwrap()
                .decode_honor_g7(true, true, wire(&v)),
            Err(AuthDecode::HonorId)
        ));
    }
    for mac in [
        "02-AB:24-35-46-57",
        "02AB2435465+",
        "000000000000",
        "020000000000",
        "010000000001",
        "02:AB:24:35:46:5",
    ] {
        let mut v = fixture();
        v["mac"] = json!(mac);
        assert!(matches!(
            AuthGattWindow::begin(true)
                .unwrap()
                .decode_honor_g7(true, true, wire(&v)),
            Err(AuthDecode::HonorMac)
        ));
    }
}
#[test]
fn every_actual_semantic_rejection_has_fixed_specific_reason() {
    for (field, value, expected) in [
        ("id", json!(null), AuthDecode::HonorId),
        ("ssid", json!("BAD"), AuthDecode::HonorSsid),
        ("ssid", json!("DIRECT-\nBAD"), AuthDecode::HonorSsid),
        ("psk", json!("short"), AuthDecode::HonorPsk),
        ("psk", json!("éééééééé"), AuthDecode::HonorPsk),
        ("mac", json!("+2:12:34:56:78:90"), AuthDecode::HonorMac),
        ("port", json!(0), AuthDecode::HonorPort),
        ("freq", json!(1), AuthDecode::HonorFrequency),
        ("freq", json!(5185), AuthDecode::HonorFrequency),
        ("freq", json!(5955), AuthDecode::HonorFrequency),
        ("key", json!("not-empty"), AuthDecode::HonorKey),
    ] {
        let mut v = fixture();
        v[field] = value;
        let actual = AuthGattWindow::begin(true)
            .unwrap()
            .decode_honor_g7(true, true, wire(&v));
        assert!(
            matches!(actual,Err(x) if x==expected),
            "wrong reason for {field}"
        );
    }
}

#[test]
fn zero_is_only_unspecified_candidate_not_valid_center() {
    let mut v = fixture();
    v["freq"] = json!(0);
    let p = AuthGattWindow::begin(true)
        .unwrap()
        .decode_honor_g7(true, true, wire(&v))
        .unwrap();
    assert_eq!(p.frequency(), Some(0));
    assert!(!valid_frequency(0));
    v["freq"] = json!(6);
    assert!(matches!(
        AuthGattWindow::begin(true)
            .unwrap()
            .decode_honor_g7(true, true, wire(&v)),
        Err(AuthDecode::HonorFrequency)
    ));
}
