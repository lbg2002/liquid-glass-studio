//! Strict public-reference MTA envelope parser. No radio / network / trust.
//! GATT read/write shapes alone do not authenticate the other device.
//! Legacy cipher permitted only by explicit owner consent and authenticated system GATT gate.
use base64::{Engine, engine::general_purpose::STANDARD};
use openssl::{
    bn::BigNumContext,
    ec::{EcGroup, EcKey, EcPoint},
    nid::Nid,
    pkey::{PKey, Private, Public},
};
use openssl::{
    derive::Deriver,
    symm::{Cipher, Crypter, Mode},
};
use serde::Deserialize;
use serde_json::value::RawValue;
use std::time::{Duration, Instant};
use zeroize::Zeroizing;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EnvelopeResult {
    InvalidInput,
    InvalidLocalKey,
    FormatRejected,
    PublicKeyRejected,
    Reflection,
    FieldRangeRejected,
    ReferenceShapeOnly,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct P2p<'a> {
    #[serde(borrow)]
    id: Option<&'a RawValue>,
    #[serde(borrow)]
    ssid: &'a RawValue,
    #[serde(borrow)]
    psk: &'a RawValue,
    #[serde(borrow)]
    mac: &'a RawValue,
    port: u16,
    #[serde(borrow)]
    key: &'a RawValue,
    #[serde(rename = "catShare")]
    cat_share: Option<i32>,
}

fn b64(raw: &RawValue, min: usize, max: usize) -> Option<Zeroizing<Vec<u8>>> {
    if raw.get().len() > 6 * (4 * max.div_ceil(3) + 8) + 2 {
        return None;
    }
    let wire = Zeroizing::new(serde_json::from_str::<String>(raw.get()).ok()?);
    let (s, _layout) = super::base64_wire::normalize(&wire)?;
    if s.len() > 4 * max.div_ceil(3) {
        return None;
    }
    let mut out = Zeroizing::new(vec![0; max + 2]);
    let n = STANDARD.decode_slice(s.as_bytes(), &mut out).ok()?;
    if !(min..=max).contains(&n) {
        return None;
    }
    out.truncate(n);
    let mut canonical = Zeroizing::new(vec![0; 4 * max.div_ceil(3)]);
    let n = STANDARD.encode_slice(out.as_slice(), &mut canonical).ok()?;
    if canonical[..n] != *s.as_bytes() {
        return None;
    }
    Some(out)
}

fn reference_key(bytes: &[u8]) -> Option<PKey<Public>> {
    if let Some(k) = super::p256_spki(bytes) {
        return Some(k);
    }
    // Public source supports uncompressed SEC1 as a fallback. Compressed or
    // URL-safe representations remain diagnostic-only until wire evidence.
    if bytes.len() != 65 || bytes[0] != 4 {
        return None;
    }
    let group = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).ok()?;
    let mut ctx = BigNumContext::new().ok()?;
    let point = EcPoint::from_bytes(&group, bytes, &mut ctx).ok()?;
    if point.is_infinity(&group) || !point.is_on_curve(&group, &mut ctx).ok()? {
        return None;
    }
    let key = EcKey::from_public_key(&group, &point).ok()?;
    key.check_key().ok()?;
    PKey::from_ec_key(key).ok()
}

/// One call returns only a fixed enum: no raw fields, keys, identifiers,
/// credentials or decrypted material. A matching public-reference shape is
/// still rejected for real transfer pending independent authenticated channel.
pub fn inspect(input: Zeroizing<Vec<u8>>, local_der: &[u8]) -> EnvelopeResult {
    use EnvelopeResult::*;
    if input.is_empty() || input.len() > 4096 {
        return InvalidInput;
    }
    let Some(local) = super::p256_spki(local_der) else {
        return InvalidLocalKey;
    };
    let Ok(e) = serde_json::from_slice::<P2p<'_>>(&input) else {
        return FormatRejected;
    };
    // serde's standard optional-field treatment can conflate an explicit null
    // with absence; duplicate optional fields are nevertheless rejected.
    if e.port == 0 || e.cat_share.is_some_and(|v| v < 0) {
        return FieldRangeRejected;
    }
    if let Some(id) = e.id {
        let Ok(s) = serde_json::from_str::<String>(id.get()) else {
            return FieldRangeRejected;
        };
        let s = Zeroizing::new(s);
        if s.is_empty() || s.len() > 128 || s.chars().any(char::is_control) {
            return FieldRangeRejected;
        }
    }
    let Some(peer) = b64(e.key, 65, 128).and_then(|b| reference_key(&b)) else {
        return PublicKeyRejected;
    };
    if peer.public_eq(&local) {
        return Reflection;
    }
    // CTR is length-preserving; this is lexical/range validation only.
    // Strict public reference: 1..32 SSID octets, 8..64 PSK octets, 17 MAC
    // colon-separated ASCII octets. No guesses about other vendor semantics.
    if b64(e.ssid, 1, 32).is_none() || b64(e.psk, 8, 64).is_none() || b64(e.mac, 17, 17).is_none() {
        return FieldRangeRejected;
    }
    ReferenceShapeOnly
}

/// In-memory reference window for a standard authenticated GATT callback.
/// This is NOT proof of the system link. The sole trusted caller must verify
/// the sender unique BlueZ owner, enforce secure-read/secure-write on its own
/// GATT attributes, require the explicitly selected paired device, and bind
/// the STATUS read to that same LE connection. Never call from shape-only GATT.
pub struct AuthGattWindow {
    local: PKey<Private>,
    public_der: Vec<u8>,
    deadline: Instant,
}
/// A private, non-Debug temporary network credential bundle. No serialization.
/// Handoff to a network owner only following separate topology authorization.
pub struct NetworkParameters {
    ssid: Zeroizing<String>,
    psk: Zeroizing<String>,
    mac: Zeroizing<String>,
    port: u16,
    frequency: Option<u32>,
}
impl NetworkParameters {
    pub fn ssid(&self) -> &str {
        self.ssid.as_str()
    }
    pub fn psk(&self) -> &str {
        self.psk.as_str()
    }
    pub fn mac(&self) -> &str {
        self.mac.as_str()
    }
    pub fn port(&self) -> u16 {
        self.port
    }
    pub fn frequency(&self) -> Option<u32> {
        self.frequency
    }
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum AuthDecode {
    Unarmed,
    Expired,
    Invalid,
    Shape,
    Crypto,
    Range,
    HonorId,
    HonorKey,
    HonorSsid,
    HonorPsk,
    HonorMac,
    HonorFrequency,
    HonorPort,
}

impl AuthGattWindow {
    pub fn begin(explicit_owner_consent: bool) -> Result<Self, AuthDecode> {
        if !explicit_owner_consent {
            return Err(AuthDecode::Unarmed);
        }
        let group =
            EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).map_err(|_| AuthDecode::Crypto)?;
        let local = PKey::from_ec_key(EcKey::generate(&group).map_err(|_| AuthDecode::Crypto)?)
            .map_err(|_| AuthDecode::Crypto)?;
        let public_der = local.public_key_to_der().map_err(|_| AuthDecode::Crypto)?;
        Ok(Self {
            local,
            public_der,
            deadline: Instant::now() + Duration::from_secs(90),
        })
    }
    pub fn public_der(&self) -> &[u8] {
        &self.public_der
    }
    /// Consumes the ephemeral private key, one attempt only. The external GATT
    /// callback gate owns authenticated pairing evidence and exact user device
    /// selection; all false booleans fail closed before examining input.
    /// This may only be used after an independently authorized secure link.
    pub fn decode(
        self,
        system_authenticated_selected_link: bool,
        input: Zeroizing<Vec<u8>>,
    ) -> Result<NetworkParameters, AuthDecode> {
        if !system_authenticated_selected_link {
            return Err(AuthDecode::Unarmed);
        }
        if Instant::now() >= self.deadline {
            return Err(AuthDecode::Expired);
        }
        if inspect(Zeroizing::new(input.to_vec()), &self.public_der)
            != EnvelopeResult::ReferenceShapeOnly
        {
            return Err(AuthDecode::Shape);
        }
        let e: P2p<'_> = serde_json::from_slice(&input).map_err(|_| AuthDecode::Invalid)?;
        let peer = b64(e.key, 65, 128)
            .and_then(|b| reference_key(&b))
            .ok_or(AuthDecode::Shape)?;
        let mut d = Deriver::new(&self.local).map_err(|_| AuthDecode::Crypto)?;
        d.set_peer(&peer).map_err(|_| AuthDecode::Crypto)?;
        let shared = Zeroizing::new(d.derive_to_vec().map_err(|_| AuthDecode::Crypto)?);
        if shared.len() != 32 {
            return Err(AuthDecode::Crypto);
        }
        // Public reference cipher is NOT authenticated by itself. The
        // protected, authenticated BLE transport is mandatory above.
        // Only exact reference fields accepted. No plaintext fallback.
        let ssid = decrypt_field(e.ssid, 1, 32, &shared)?;
        let psk = decrypt_field(e.psk, 8, 64, &shared)?;
        let mac = decrypt_field(e.mac, 17, 17, &shared)?;
        if !ssid.starts_with("DIRECT-")
            || ssid.chars().any(char::is_control)
            || !psk.bytes().all(|x| (0x20..=0x7e).contains(&x))
            || (psk.len() == 64 && !psk.bytes().all(|b| b.is_ascii_hexdigit()))
            || !valid_unicast_mac(&mac)
        {
            return Err(AuthDecode::Range);
        }
        if Instant::now() >= self.deadline {
            return Err(AuthDecode::Expired);
        }
        Ok(NetworkParameters {
            ssid,
            psk,
            mac,
            port: e.port,
            frequency: None,
        })
    }

    /// Exact observed Magic6 G7 variant. It has no extra application key;
    /// parameters are only protected by the mandatory authenticated encrypted
    /// BLE link. This must never be invoked as a fallback after nonempty-key
    /// parsing/decryption failure. Caller explicitly permits only this branch
    /// for the selected, kernel-enforced authenticated LE device this session.
    pub fn decode_honor_g7(
        self,
        system_authenticated_selected_link: bool,
        explicit_honor_consent: bool,
        input: Zeroizing<Vec<u8>>,
    ) -> Result<NetworkParameters, AuthDecode> {
        if !system_authenticated_selected_link || !explicit_honor_consent {
            return Err(AuthDecode::Unarmed);
        }
        if Instant::now() >= self.deadline {
            return Err(AuthDecode::Expired);
        }
        if input.is_empty() || input.len() > 4096 {
            return Err(AuthDecode::Invalid);
        }
        let e: HonorG7<'_> = serde_json::from_slice(&input).map_err(|_| AuthDecode::Shape)?;
        let key = bounded_text(e.key, 0, 0).map_err(|_| AuthDecode::HonorKey)?;
        if !key.is_empty() {
            return Err(AuthDecode::HonorKey);
        }
        // The reference id is optional; the Honor variant carries it only as
        // a string slot. Never use it as an identity, URL, trust, or network
        // selector. Retain no decoded copy: bounded syntactically valid JSON
        // string (including empty and escaped content) is sufficient.
        if e.id.get().len() > 1024 || !e.id.get().starts_with('"') {
            return Err(AuthDecode::HonorId);
        }
        let ssid = bounded_text(e.ssid, 8, 32).map_err(|_| AuthDecode::HonorSsid)?;
        let psk = bounded_text(e.psk, 8, 64).map_err(|_| AuthDecode::HonorPsk)?;
        let mac_text = bounded_text(e.mac, 12, 17).map_err(|_| AuthDecode::HonorMac)?;
        let mac = normalize_honor_mac(&mac_text).ok_or(AuthDecode::HonorMac)?;
        if e.port == 0 {
            return Err(AuthDecode::HonorPort);
        }
        // Android WifiP2pConfig documents 0 as unspecified frequency.
        // This is only a candidate marker in this explicitly approved Honor
        // branch. Network owner must resolve one exact SSID+BSSID AP and lock
        // its real legal frequency; arbitrary nonzero values never map.
        if e.freq != 0 && !valid_frequency(e.freq) {
            return Err(AuthDecode::HonorFrequency);
        }
        if !ssid.starts_with("DIRECT-") {
            return Err(AuthDecode::HonorSsid);
        }
        if !psk.bytes().all(|b| (0x20..=0x7e).contains(&b))
            || (psk.len() == 64 && !psk.bytes().all(|b| b.is_ascii_hexdigit()))
        {
            return Err(AuthDecode::HonorPsk);
        }
        if !valid_unicast_mac(&mac) {
            return Err(AuthDecode::HonorMac);
        }
        if Instant::now() >= self.deadline {
            return Err(AuthDecode::Expired);
        }
        Ok(NetworkParameters {
            ssid,
            psk,
            mac,
            port: e.port,
            frequency: Some(e.freq),
        })
    }
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct HonorG7<'a> {
    #[serde(borrow)]
    id: &'a RawValue,
    #[serde(borrow)]
    mac: &'a RawValue,
    port: u16,
    freq: u32,
    #[serde(borrow)]
    ssid: &'a RawValue,
    #[serde(borrow)]
    psk: &'a RawValue,
    #[serde(borrow)]
    key: &'a RawValue,
}
/// Classify *before* any attempted cryptography. Unknown/duplicate/missing or
/// a nonempty key cannot select the Honor branch. This is not acceptance.
pub fn is_exact_honor_g7(input: &[u8]) -> bool {
    if input.is_empty() || input.len() > 4096 {
        return false;
    }
    serde_json::from_slice::<HonorG7<'_>>(input)
        .ok()
        .is_some_and(|e| serde_json::from_str::<&str>(e.key.get()).ok() == Some(""))
}
fn bounded_text(raw: &RawValue, min: usize, max: usize) -> Result<Zeroizing<String>, AuthDecode> {
    if raw.get().len() > 6 * max + 2 {
        return Err(AuthDecode::Range);
    }
    let s =
        Zeroizing::new(serde_json::from_str::<String>(raw.get()).map_err(|_| AuthDecode::Shape)?);
    if !(min..=max).contains(&s.len())
        || s.chars()
            .any(|c| c.is_control() || matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'))
    {
        return Err(AuthDecode::Range);
    }
    Ok(s)
}
/// Candidate Wi-Fi center frequency, MHz. Actual permission requires an
/// observed unique AP with matching SSID+BSSID+Frequency on the selected
/// physical adapter; this list is not a regulatory/channel authorization.
pub fn valid_frequency(f: u32) -> bool {
    ((2412..=2472).contains(&f) && (f - 2412) % 5 == 0)
        || f == 2484
        || ((5180..=5320).contains(&f) && (f - 5180) % 20 == 0)
        || ((5500..=5720).contains(&f) && (f - 5500) % 20 == 0)
        || ((5745..=5885).contains(&f) && (f - 5745) % 20 == 0)
    // Current station profile uses WPA2-PSK, not 6GHz WPA3.
}
fn decrypt_field(
    raw: &RawValue,
    min: usize,
    max: usize,
    key: &[u8],
) -> Result<Zeroizing<String>, AuthDecode> {
    let b = b64(raw, min, max).ok_or(AuthDecode::Shape)?;
    let mut c = Crypter::new(
        Cipher::aes_256_ctr(),
        Mode::Decrypt,
        key,
        Some(b"0102030405060708"),
    )
    .map_err(|_| AuthDecode::Crypto)?;
    c.pad(false);
    let mut out = Zeroizing::new(vec![0; b.len() + 16]);
    let n = c.update(&b, &mut out).map_err(|_| AuthDecode::Crypto)?;
    let f = c.finalize(&mut out[n..]).map_err(|_| AuthDecode::Crypto)?;
    if n + f != b.len() {
        return Err(AuthDecode::Crypto);
    }
    out.truncate(n + f);
    let s = std::str::from_utf8(&out).map_err(|_| AuthDecode::Range)?;
    Ok(Zeroizing::new(s.to_owned()))
}
/// Equivalent textual MAC forms only: 12 hex digits or six octets with a
/// consistent colon/dash separator. Canonical lower-case colon form is passed
/// to the existing exact BSSID check. Never guess addresses or change roles.
fn normalize_honor_mac(s: &str) -> Option<Zeroizing<String>> {
    let b = s.as_bytes();
    let mut hex = Zeroizing::new(String::new());
    if b.len() == 12 {
        if !b.iter().all(|x| x.is_ascii_hexdigit()) {
            return None;
        }
        hex.push_str(s)
    } else if b.len() == 17 {
        let sep = b[2];
        if !matches!(sep, b':' | b'-') {
            return None;
        }
        for i in 0..6 {
            let j = i * 3;
            if !b[j..j + 2].iter().all(|x| x.is_ascii_hexdigit()) || (i < 5 && b[j + 2] != sep) {
                return None;
            }
            hex.push_str(std::str::from_utf8(&b[j..j + 2]).ok()?);
        }
    } else {
        return None;
    }
    let mut canonical = Zeroizing::new(String::new());
    for (i, pair) in hex.as_bytes().chunks_exact(2).enumerate() {
        if i != 0 {
            canonical.push(':')
        }
        canonical.push(pair[0].to_ascii_lowercase() as char);
        canonical.push(pair[1].to_ascii_lowercase() as char);
    }
    if !valid_unicast_mac(&canonical) {
        return None;
    }
    Some(canonical)
}
fn valid_unicast_mac(s: &str) -> bool {
    let mut bytes = [0u8; 6];
    let mut n = 0;
    for component in s.split(':') {
        if n == 6 || component.len() != 2 || !component.bytes().all(|b| b.is_ascii_hexdigit()) {
            return false;
        }
        let Ok(v) = u8::from_str_radix(component, 16) else {
            return false;
        };
        bytes[n] = v;
        n += 1;
    }
    n == 6 && bytes[0] & 1 == 0 && bytes.iter().any(|b| *b != 0) && bytes != [2, 0, 0, 0, 0, 0]
}
#[cfg(test)]
mod tests {
    use super::*;
    use openssl::{
        derive::Deriver,
        symm::{Cipher, decrypt, encrypt},
    };
    fn fresh() -> PKey<Private> {
        PKey::from_ec_key(
            EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap(),
        )
        .unwrap()
    }
    fn secret(a: &PKey<Private>, b: &PKey<Private>) -> Zeroizing<Vec<u8>> {
        let mut d = Deriver::new(a).unwrap();
        d.set_peer(b).unwrap();
        Zeroizing::new(d.derive_to_vec().unwrap())
    }
    fn fixture(peer: &PKey<Private>) -> serde_json::Value {
        serde_json::json!({"id":"fixture","ssid":STANDARD.encode(b"abcdefgh"),"psk":STANDARD.encode(b"1234567890"),"mac":STANDARD.encode([0u8;17]),"port":43512,"key":STANDARD.encode(peer.public_key_to_der().unwrap()),"catShare":1})
    }
    fn inspect_v(v: &serde_json::Value, local: &PKey<Private>) -> EnvelopeResult {
        inspect(
            Zeroizing::new(v.to_string().into_bytes()),
            &local.public_key_to_der().unwrap(),
        )
    }
    #[test]
    fn strict_reference_shape_and_java_escapes() {
        let (local, peer) = (fresh(), fresh());
        let v = fixture(&peer);
        let plain = v.to_string();
        let escaped = plain
            .replace('/', "\\/")
            .replace("fixture", "fixt\\u0075re");
        for wire in [plain, escaped] {
            assert_eq!(
                inspect(
                    Zeroizing::new(wire.into_bytes()),
                    &local.public_key_to_der().unwrap()
                ),
                EnvelopeResult::ReferenceShapeOnly
            );
        }
    }
    #[test]
    fn known_bounds_unknown_duplicates_reflection() {
        let (local, peer) = (fresh(), fresh());
        let mut v = fixture(&peer);
        v["unrecognized"] = serde_json::json!({});
        assert_eq!(inspect_v(&v, &local), EnvelopeResult::FormatRejected);
        let s = fixture(&peer).to_string().replacen('{', "{\"id\":null,", 1);
        assert_eq!(
            inspect(
                Zeroizing::new(s.into_bytes()),
                &local.public_key_to_der().unwrap()
            ),
            EnvelopeResult::FormatRejected
        );
        for (field, value) in [
            ("port", serde_json::json!(0)),
            ("psk", serde_json::json!("YQ==")),
            ("mac", serde_json::json!("YQ==")),
            ("catShare", serde_json::json!(-1)),
        ] {
            let mut v = fixture(&peer);
            v[field] = value;
            assert_eq!(inspect_v(&v, &local), EnvelopeResult::FieldRangeRejected);
        }
        let mut v = fixture(&peer);
        v["key"] = serde_json::Value::Null;
        assert_eq!(inspect_v(&v, &local), EnvelopeResult::PublicKeyRejected);
        assert_eq!(
            inspect_v(&fixture(&local), &local),
            EnvelopeResult::Reflection
        );
    }
    #[test]
    fn android_default_wrapped_reference_is_shape_compatible_but_unknown_still_rejected() {
        let (local, peer) = (fresh(), fresh());
        for sep in ["\n", "\r\n"] {
            let mut v = fixture(&peer);
            for name in ["key", "ssid", "psk", "mac"] {
                let text = v[name].as_str().unwrap();
                let mut wrapped = String::new();
                for row in text.as_bytes().chunks(76) {
                    wrapped.push_str(std::str::from_utf8(row).unwrap());
                    wrapped.push_str(sep);
                }
                v[name] = serde_json::Value::String(wrapped);
            }
            assert_eq!(inspect_v(&v, &local), EnvelopeResult::ReferenceShapeOnly);
            v["unreviewedExtension"] = serde_json::json!(true);
            assert_eq!(inspect_v(&v, &local), EnvelopeResult::FormatRejected);
        }
    }
    #[test]
    fn public_reference_crypto_synthetic_only_and_integrity_failure() {
        // Public reference cattysend c0b2c757 ECDH raw secret, AES CTR
        // with the same ASCII IV for each field. Test proves incompatibility
        // with auth requirements; this code is absent from production.
        let (a, b) = (fresh(), fresh());
        let (ka, kb) = (secret(&a, &b), secret(&b, &a));
        assert_eq!(ka.len(), 32);
        assert_eq!(ka.as_slice(), kb.as_slice());
        let iv = b"0102030405060708";
        let cipher = Cipher::aes_256_ctr();
        let mut v = fixture(&b);
        let ssid = b"DIRECT-SYNTHETIC";
        let psk = b"safe-fixture-password";
        let mac = b"02:00:00:00:00:02";
        for (name, p) in [
            ("ssid", ssid.as_slice()),
            ("psk", psk.as_slice()),
            ("mac", mac.as_slice()),
        ] {
            let c = Zeroizing::new(encrypt(cipher, &kb, Some(iv), p).unwrap());
            assert_eq!(decrypt(cipher, &ka, Some(iv), &c).unwrap(), p);
            v[name] = serde_json::Value::String(STANDARD.encode(&*c));
        }
        assert_eq!(inspect_v(&v, &a), EnvelopeResult::ReferenceShapeOnly);
        let mut c = Zeroizing::new(STANDARD.decode(v["ssid"].as_str().unwrap()).unwrap());
        c[7] ^= 1;
        let altered = Zeroizing::new(decrypt(cipher, &ka, Some(iv), &c).unwrap());
        assert_ne!(altered.as_slice(), ssid);
        v["ssid"] = serde_json::Value::String(STANDARD.encode(&*c));
        // An attacker-modified ciphertext can have identical valid outer shape.
        assert_eq!(inspect_v(&v, &a), EnvelopeResult::ReferenceShapeOnly);
    }

    #[test]
    fn authenticated_gate_only_returns_valid_temporary_params() {
        let win = AuthGattWindow::begin(true).unwrap();
        let peer = fresh();
        let remote = PKey::public_key_from_der(win.public_der()).unwrap();
        let mut derive = Deriver::new(&peer).unwrap();
        derive.set_peer(&remote).unwrap();
        let k = Zeroizing::new(derive.derive_to_vec().unwrap());
        let mut v = fixture(&peer);
        for (name, p) in [
            ("ssid", "DIRECT-Fixture"),
            ("psk", "fixture-password"),
            ("mac", "02:00:00:00:00:01"),
        ] {
            v[name] = serde_json::Value::String(
                STANDARD.encode(
                    encrypt(
                        Cipher::aes_256_ctr(),
                        &k,
                        Some(b"0102030405060708"),
                        p.as_bytes(),
                    )
                    .unwrap(),
                ),
            );
        }
        let deny = AuthGattWindow::begin(true).unwrap();
        assert!(matches!(
            deny.decode(false, Zeroizing::new(v.to_string().into_bytes())),
            Err(AuthDecode::Unarmed)
        ));
        let n = win
            .decode(true, Zeroizing::new(v.to_string().into_bytes()))
            .unwrap();
        assert_eq!(n.ssid(), "DIRECT-Fixture");
        assert_eq!(n.psk(), "fixture-password");
        assert_eq!(n.mac(), "02:00:00:00:00:01");
        assert_eq!(n.port(), 43512);
        assert!(matches!(
            AuthGattWindow::begin(false),
            Err(AuthDecode::Unarmed)
        ));
    }
}
