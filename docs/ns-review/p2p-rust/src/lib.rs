//! Offline native-share candidate classifier and independent cryptographic
//! evidence reference. No transport, GATT, NM, filesystem or TLS entry point.
//! A wire candidate is always rejected; this does not implement a native
//! sender's authenticated protocol. Never invoke on real requests untreated.
use base64::{Engine, engine::general_purpose::STANDARD};
use openssl::{
    hash::MessageDigest,
    nid::Nid,
    pkey::{PKey, Public},
    rand::rand_bytes,
    sha::sha256,
    sign::Verifier,
};
use serde::{
    Deserialize,
    de::{self, IgnoredAny, MapAccess, Visitor},
};
use zeroize::Zeroizing;

const MAX_WIRE: usize = 4096;

#[derive(Debug, PartialEq, Eq)]
pub enum Candidate {
    Unarmed,
    Consumed,
    FormatRejected,
    NoEncryptedShape,
    PublicKeyRejected,
    ShapeOnlyRejected,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Observation {
    pub result: Candidate,
    pub public_key_present: bool,
    pub public_key_valid: bool,
    pub ciphertext_shape: bool,
    pub unknown_fields: bool,
}
impl Observation {
    fn blocked(result: Candidate) -> Self {
        Self {
            result,
            public_key_present: false,
            public_key_valid: false,
            ciphertext_shape: false,
            unknown_fields: false,
        }
    }
}
#[derive(Default)]
struct Envelope<'a> {
    id: Option<Option<&'a str>>,
    ssid: Option<&'a str>,
    psk: Option<&'a str>,
    mac: Option<&'a str>,
    port: Option<u16>,
    key: Option<Option<&'a str>>,
    cat_share: Option<Option<u32>>,
    unknown: bool,
}
impl<'de> Deserialize<'de> for Envelope<'de> {
    fn deserialize<D: de::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> Visitor<'de> for V {
            type Value = Envelope<'de>;
            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("bounded map")
            }
            fn visit_map<M: MapAccess<'de>>(self, mut map: M) -> Result<Self::Value, M::Error> {
                let mut e = Envelope::default();
                while let Some(name) = map.next_key::<&str>()? {
                    macro_rules! once {
                        ($field:ident) => {{
                            if e.$field.is_some() {
                                return Err(de::Error::custom("duplicate"));
                            }
                            e.$field = Some(map.next_value()?);
                        }};
                    }
                    match name {
                        "id" => once!(id),
                        "ssid" => once!(ssid),
                        "psk" => once!(psk),
                        "mac" => once!(mac),
                        "port" => once!(port),
                        "key" => once!(key),
                        "catShare" => once!(cat_share),
                        _ => {
                            e.unknown = true;
                            map.next_value::<IgnoredAny>()?;
                        }
                    }
                }
                Ok(e)
            }
        }
        d.deserialize_map(V)
    }
}

fn b64_shape(s: &str, max: usize) -> Option<Zeroizing<Vec<u8>>> {
    if s.is_empty() || s.len() > 4 * max.div_ceil(3) {
        return None;
    }
    let mut bytes = Zeroizing::new(vec![0u8; max + 2]);
    let n = STANDARD.decode_slice(s, &mut bytes).ok()?;
    if n == 0 || n > max {
        return None;
    }
    bytes.truncate(n);
    let mut encoded = Zeroizing::new(vec![0u8; 4 * max.div_ceil(3)]);
    let m = STANDARD.encode_slice(&*bytes, &mut encoded).ok()?;
    if &encoded[..m] != s.as_bytes() {
        return None;
    }
    Some(bytes)
}

fn p256_spki(der: &[u8]) -> Option<PKey<Public>> {
    let key = PKey::public_key_from_der(der).ok()?;
    let ec = key.ec_key().ok()?;
    if ec.group().curve_name() != Some(Nid::X9_62_PRIME256V1) || ec.check_key().is_err() {
        return None;
    }
    if key.public_key_to_der().ok()?.as_slice() != der {
        return None;
    }
    Some(key)
}

pub struct ShapeWindow {
    local_public_der: Option<Vec<u8>>,
    used: bool,
}
impl ShapeWindow {
    /// No user authorization means no window, even if public bytes are supplied.
    /// The public key is not an identity. Caller must own a fresh real key.
    pub fn new(user_authorized_window: bool, local_public_der: Vec<u8>) -> Self {
        let local_public_der = if user_authorized_window && p256_spki(&local_public_der).is_some() {
            Some(local_public_der)
        } else {
            None
        };
        Self {
            local_public_der,
            used: false,
        }
    }

    /// Consumes owned bytes and clears the allocation on scope exit.
    /// Borrow-only serde values reject escaped string allocations. No decoded
    /// field values are returned, logged, copied to disk, or used to connect.
    pub fn classify(&mut self, input: Zeroizing<Vec<u8>>) -> Candidate {
        self.observe(input).result
    }
    pub fn observe(&mut self, input: Zeroizing<Vec<u8>>) -> Observation {
        if self.used {
            return Observation::blocked(Candidate::Consumed);
        }
        let Some(local_pub) = self.local_public_der.take() else {
            return Observation::blocked(Candidate::Unarmed);
        };
        self.used = true;
        if input.is_empty() || input.len() > MAX_WIRE {
            return Observation::blocked(Candidate::FormatRejected);
        }
        let Ok(e) = serde_json::from_slice::<Envelope<'_>>(&input) else {
            return Observation::blocked(Candidate::FormatRejected);
        };
        let mut o = Observation::blocked(Candidate::FormatRejected);
        o.unknown_fields = e.unknown;
        o.public_key_present = e.key.flatten().is_some_and(|s| !s.is_empty());
        if let Some(key) = e.key.flatten() {
            o.public_key_valid = b64_shape(key, 128)
                .is_some_and(|peer| *peer != local_pub && p256_spki(&peer).is_some());
        }
        o.ciphertext_shape = [(e.ssid, 32), (e.psk, 64), (e.mac, 32)]
            .iter()
            .all(|(v, n)| v.is_some_and(|s| b64_shape(s, *n).is_some()));
        if e.unknown
            || e.port.is_none_or(|p| p == 0)
            || e.id
                .flatten()
                .is_some_and(|id| id.is_empty() || id.len() > 128)
            || e.cat_share.flatten().is_some_and(|v| v > i32::MAX as u32)
            || e.ssid.is_none()
            || e.psk.is_none()
            || e.mac.is_none()
        {
            return o;
        }
        if !o.public_key_present {
            o.result = Candidate::NoEncryptedShape;
        } else if !o.public_key_valid {
            o.result = Candidate::PublicKeyRejected;
        } else if o.ciphertext_shape {
            o.result = Candidate::ShapeOnlyRejected;
        }
        o
    }
}

/// OFFLINE REFERENCE ONLY: how an independently authenticated peer could bind
/// a fresh nonce, TLS leaf certificate DER, and exact file digest. Public MTA
/// reference has no such authenticated proof. Never derive this key from a
/// peer-provided BLE field. TLS must independently prove possession of the
/// authenticated leaf key using a real verified TLS handshake.
pub struct EvidenceWindow {
    trusted_key: PKey<Public>,
    nonce: [u8; 32],
    used: bool,
}
#[derive(Debug, PartialEq, Eq)]
pub enum Proof {
    Consumed,
    Invalid,
    OfflineEvidenceVerified,
}

fn transcript(nonce: &[u8; 32], tls_leaf_der: &[u8], file_digest: &[u8; 32]) -> Vec<u8> {
    // Fixed-length fields and explicit protocol domain, not a proprietary wire format.
    let mut out = b"NS01-OFFLINE-EVIDENCE-v1\0".to_vec();
    out.extend_from_slice(nonce);
    out.extend_from_slice(&sha256(tls_leaf_der));
    out.extend_from_slice(file_digest);
    out
}
impl EvidenceWindow {
    /// trusted_spki must be independently established by a legitimate external
    /// trust path (not on first observation, not from BLE).
    pub fn begin(trusted_spki: &[u8]) -> Option<Self> {
        let trusted_key = p256_spki(trusted_spki)?;
        let mut nonce = [0; 32];
        rand_bytes(&mut nonce).ok()?;
        Some(Self {
            trusted_key,
            nonce,
            used: false,
        })
    }
    pub fn nonce(&self) -> [u8; 32] {
        self.nonce
    }
    /// This is NOT a TLS implementation, certificate validation or file receiver.
    /// Real caller must use verified TLS and check the exact leaf/manifest before
    /// download, after concrete user approval of that identified request.
    pub fn verify(
        &mut self,
        tls_leaf_der: &[u8],
        file_digest: &[u8; 32],
        signature: &[u8],
    ) -> Proof {
        if self.used {
            return Proof::Consumed;
        }
        self.used = true;
        if tls_leaf_der.is_empty()
            || tls_leaf_der.len() > 16384
            || signature.is_empty()
            || signature.len() > 128
        {
            return Proof::Invalid;
        }
        let Ok(mut verifier) = Verifier::new(MessageDigest::sha256(), &self.trusted_key) else {
            return Proof::Invalid;
        };
        if verifier
            .update(&transcript(&self.nonce, tls_leaf_der, file_digest))
            .is_err()
        {
            return Proof::Invalid;
        }
        if verifier.verify(signature).unwrap_or(false) {
            Proof::OfflineEvidenceVerified
        } else {
            Proof::Invalid
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use openssl::{
        ec::{EcGroup, EcKey},
        pkey::Private,
        sign::Signer,
    };
    fn key() -> PKey<Private> {
        PKey::from_ec_key(
            EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap(),
        )
        .unwrap()
    }
    fn shape() -> ShapeWindow {
        ShapeWindow::new(true, key().public_key_to_der().unwrap())
    }
    fn wire(peer_der: &[u8]) -> Zeroizing<Vec<u8>> {
        Zeroizing::new(format!(r#"{{"id":"fixture","ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1234,"key":"{}"}}"#,STANDARD.encode(peer_der)).into_bytes())
    }
    fn bytes(s: &str) -> Zeroizing<Vec<u8>> {
        Zeroizing::new(s.as_bytes().to_vec())
    }
    #[test]
    fn shape_is_rejected_and_consumed() {
        let mut w = shape();
        let peer = key().public_key_to_der().unwrap();
        assert_eq!(w.classify(wire(&peer)), Candidate::ShapeOnlyRejected);
        assert_eq!(w.classify(wire(&peer)), Candidate::Consumed);
    }
    #[test]
    fn no_consent_and_reflection() {
        let k = key().public_key_to_der().unwrap();
        assert_eq!(
            ShapeWindow::new(false, k.clone()).classify(wire(&k)),
            Candidate::Unarmed
        );
        assert_eq!(
            ShapeWindow::new(true, k.clone()).classify(wire(&k)),
            Candidate::PublicKeyRejected
        );
    }
    #[test]
    fn no_plaintext_downgrade() {
        assert_eq!(
            shape().classify(bytes(
                r#"{"ssid":"plain","psk":"plain","mac":"plain","port":1}"#
            )),
            Candidate::NoEncryptedShape
        );
    }
    #[test]
    fn duplicate_unknown_invalid_and_abuse() {
        for s in [
            r#"{"ssid":"a","psk":"a","mac":"a","port":1,"port":2}"#,
            r#"{"ssid":"a","psk":"a","mac":"a","port":1,"x":2}"#,
            r#"{"ssid":"a","psk":"a","mac":"a","port":0}"#,
            r#"{"ssid":"a","psk":"a","mac":"a","port":65536}"#,
            r#"{"ssid":"\u0061","psk":"a","mac":"a","port":1}"#,
        ] {
            assert_eq!(
                shape().classify(bytes(s)),
                Candidate::FormatRejected,
                "synthetic case: {}",
                s
            );
        }
        let mut w = shape();
        assert_eq!(
            w.classify(Zeroizing::new(vec![b'x'; 4097])),
            Candidate::FormatRejected
        );
        assert_eq!(
            w.classify(wire(&key().public_key_to_der().unwrap())),
            Candidate::Consumed
        );
    }
    #[test]
    fn bogus_public_key_rejected() {
        assert_eq!(
            shape().classify(wire(&[1, 2, 3])),
            Candidate::PublicKeyRejected
        );
    }
    #[test]
    fn shape_does_not_prove_cross_window_replay() {
        let peer = key().public_key_to_der().unwrap();
        assert_eq!(shape().classify(wire(&peer)), Candidate::ShapeOnlyRejected);
        assert_eq!(shape().classify(wire(&peer)), Candidate::ShapeOnlyRejected);
    }
    #[test]
    fn unknown_extension_flag_is_only_boolean() {
        let mut f = wire(&key().public_key_to_der().unwrap());
        f.pop();
        f.extend_from_slice(br#", "syntheticExtension": {"nested":[1,"hidden"]}}"#);
        let o = shape().observe(f);
        assert_eq!(o.result, Candidate::FormatRejected);
        assert!(
            o.unknown_fields && o.public_key_present && o.public_key_valid && o.ciphertext_shape
        );
    }
    #[test]
    fn no_key_reports_shape_but_rejects() {
        let o = shape().observe(bytes(
            r#"{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1}"#,
        ));
        assert_eq!(o.result, Candidate::NoEncryptedShape);
        assert!(!o.public_key_present && !o.public_key_valid && o.ciphertext_shape);
    }
    fn sign(k: &PKey<Private>, nonce: &[u8; 32], cert: &[u8], digest: &[u8; 32]) -> Vec<u8> {
        let mut s = Signer::new(MessageDigest::sha256(), k).unwrap();
        s.update(&transcript(nonce, cert, digest)).unwrap();
        s.sign_to_vec().unwrap()
    }
    #[test]
    fn reference_aead_hkdf_rejects_mismatched_transcript_and_tamper() {
        use openssl::{
            derive::Deriver,
            md::Md,
            pkey::Id,
            pkey_ctx::PkeyCtx,
            symm::{Cipher, decrypt_aead, encrypt_aead},
        };
        fn derive(
            local: &PKey<Private>,
            peer: &PKey<Private>,
            salt: &[u8],
            info: &[u8],
        ) -> Zeroizing<Vec<u8>> {
            let mut d = Deriver::new(local).unwrap();
            d.set_peer(peer).unwrap();
            let secret = Zeroizing::new(d.derive_to_vec().unwrap());
            let mut ctx = PkeyCtx::new_id(Id::HKDF).unwrap();
            ctx.derive_init().unwrap();
            ctx.set_hkdf_md(Md::sha256()).unwrap();
            ctx.set_hkdf_key(&secret).unwrap();
            ctx.set_hkdf_salt(salt).unwrap();
            ctx.add_hkdf_info(info).unwrap();
            let mut out = Zeroizing::new(vec![0; 32]);
            assert_eq!(ctx.derive(Some(&mut out)).unwrap(), 32);
            out
        }
        let alice = key();
        let bob = key();
        let mut nonce = [0u8; 32];
        rand_bytes(&mut nonce).unwrap();
        let aad = transcript(&nonce, b"synthetic TLS leaf", &sha256(b"synthetic file"));
        let a = derive(&alice, &bob, &nonce, &aad);
        let b = derive(&bob, &alice, &nonce, &aad);
        let mut iv = [0u8; 12];
        rand_bytes(&mut iv).unwrap();
        let mut tag = [0u8; 16];
        let ciphertext = encrypt_aead(
            Cipher::aes_256_gcm(),
            &a,
            Some(&iv),
            &aad,
            b"synthetic payload",
            &mut tag,
        )
        .unwrap();
        assert_eq!(
            decrypt_aead(
                Cipher::aes_256_gcm(),
                &b,
                Some(&iv),
                &aad,
                &ciphertext,
                &tag
            )
            .unwrap(),
            b"synthetic payload"
        );
        assert!(
            decrypt_aead(
                Cipher::aes_256_gcm(),
                &b,
                Some(&iv),
                b"other transcript",
                &ciphertext,
                &tag
            )
            .is_err()
        );
        let mut forged = ciphertext.clone();
        forged[0] ^= 1;
        assert!(decrypt_aead(Cipher::aes_256_gcm(), &b, Some(&iv), &aad, &forged, &tag).is_err());
        tag[0] ^= 1;
        assert!(
            decrypt_aead(
                Cipher::aes_256_gcm(),
                &b,
                Some(&iv),
                &aad,
                &ciphertext,
                &tag
            )
            .is_err()
        );
    }
    #[test]
    fn authentic_fixture_and_consumption() {
        let trusted = key();
        let spki = trusted.public_key_to_der().unwrap();
        let mut w = EvidenceWindow::begin(&spki).unwrap();
        let cert = b"synthetic leaf bytes, not actual TLS";
        let digest = sha256(b"synthetic file bytes");
        let sig = sign(&trusted, &w.nonce(), cert, &digest);
        assert_eq!(
            w.verify(cert, &digest, &sig),
            Proof::OfflineEvidenceVerified
        );
        assert_eq!(w.verify(cert, &digest, &sig), Proof::Consumed);
    }
    #[test]
    fn nonce_cert_manifest_and_wrong_identity_fail() {
        let trusted = key();
        let spki = trusted.public_key_to_der().unwrap();
        let cert = b"synthetic leaf";
        let digest = sha256(b"file");
        let prior = EvidenceWindow::begin(&spki).unwrap();
        let old = sign(&trusted, &prior.nonce(), cert, &digest);
        let mut w = EvidenceWindow::begin(&spki).unwrap();
        assert_ne!(prior.nonce(), w.nonce());
        assert_eq!(w.verify(cert, &digest, &old), Proof::Invalid);
        for kind in 0..3 {
            let mut w = EvidenceWindow::begin(&spki).unwrap();
            let outsider = key();
            let signer = if kind == 2 { &outsider } else { &trusted };
            let sig = sign(signer, &w.nonce(), cert, &digest);
            let wrong_cert = if kind == 0 {
                b"changed leaf".as_slice()
            } else {
                cert
            };
            let wrong_digest = if kind == 1 {
                sha256(b"changed file")
            } else {
                digest
            };
            assert_eq!(w.verify(wrong_cert, &wrong_digest, &sig), Proof::Invalid);
        }
    }
}

/// Offline diagnostic for first-frame errors. Never accepts, extracts or echoes
/// a value. An incomplete object is not proof of ATT fragmentation; callers
/// would need independently observed prepare/offset metadata to support it.
#[derive(Debug, PartialEq, Eq)]
pub enum FirstFrame {
    EmptyOrOversize,
    NotUtf8,
    NotObjectPrefix,
    PrefixedJsonCandidate,
    JsonEof,
    JsonInvalid,
    CompleteJsonObject,
}
pub fn classify_framing(input: Zeroizing<Vec<u8>>) -> FirstFrame {
    if input.is_empty() || input.len() > MAX_WIRE {
        return FirstFrame::EmptyOrOversize;
    }
    // Distinguish possible short binary framing, without stripping any prefix
    // for acceptance. Only a bounded 16-byte prefix and syntactically complete
    // JSON tail are considered; the value/offset are never returned.
    if let Some(i) = input.iter().take(17).position(|v| *v == b'{') {
        if i > 0 && input[..i].iter().any(|v| !matches!(v,b' '|b'\r'|b'\n'|b'\t')) &&
            serde_json::from_slice::<IgnoredAny>(&input[i..]).is_ok() {
            return FirstFrame::PrefixedJsonCandidate;
        }
    }
    if std::str::from_utf8(&input).is_err() {
        return FirstFrame::NotUtf8;
    }
    if input.iter().copied().find(|b| !matches!(b,b' '|b'\r'|b'\n'|b'\t')) != Some(b'{') {
        return FirstFrame::NotObjectPrefix;
    }
    match serde_json::from_slice::<IgnoredAny>(&input) {
        Ok(_) => FirstFrame::CompleteJsonObject,
        Err(e) if e.is_eof() => FirstFrame::JsonEof,
        Err(_) => FirstFrame::JsonInvalid,
    }
}

#[cfg(test)]
mod framing_tests {
    use super::*;
    fn classify(b:&[u8])->FirstFrame { classify_framing(Zeroizing::new(b.to_vec())) }
    #[test] fn framing_diagnostics_are_nonidentifying() {
        assert_eq!(classify(b""),FirstFrame::EmptyOrOversize);
        assert_eq!(classify(&[b'x';4097]),FirstFrame::EmptyOrOversize);
        assert_eq!(classify(&[0xff,0x01]),FirstFrame::NotUtf8);
        assert_eq!(classify(b"\x00\x01{}"),FirstFrame::PrefixedJsonCandidate);
        assert_eq!(classify(b"\xff\x00{\"fixture\":1}"),FirstFrame::PrefixedJsonCandidate);
        assert_eq!(classify(b"prefix{"),FirstFrame::NotObjectPrefix);
        assert_eq!(classify(b"{\"fixture\":"),FirstFrame::JsonEof);
        assert_eq!(classify(b"{\"fixture\":}"),FirstFrame::JsonInvalid);
        assert_eq!(classify(b"{\"unknown\":\"do-not-echo\"}"),FirstFrame::CompleteJsonObject);
        assert_eq!(classify(b"{\"nested\":{\"x\":[1,true]}}"),FirstFrame::CompleteJsonObject);
    }
    #[test] fn complete_json_is_not_known_schema() {
        let input=b"{\"unknown\":\"fixture\"}";
        assert_eq!(classify(input),FirstFrame::CompleteJsonObject);
        // This classification cannot authorize anything, independently of framing.
        assert_eq!(ShapeWindow::new(false,vec![]).classify(Zeroizing::new(input.to_vec())),
            Candidate::Unarmed);
    }
}

pub mod diagnostic;
pub mod diagnostic_g5;
pub mod key_format;
pub mod receive_fixture;
pub mod session_tls;
pub mod native_receive;

pub mod mta_reference;

pub mod base64_wire;

pub mod schema_review;

pub mod schema_variants;

pub mod honor_range_diagnostic;

pub mod native_send;

pub mod outbound_reference;

pub mod outbound_transport;
