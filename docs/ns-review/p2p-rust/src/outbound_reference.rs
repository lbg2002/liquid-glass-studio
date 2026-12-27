//! Outbound public-reference STATUS -> encrypted P2P envelope. NOT an Honor
//! receiver dialect proof and NOT a BlueZ authentication implementation.
//! Only one explicit, independently authenticated selected LE connection and
//! an independently verified temporary local GO may authorize a wire write.
//! The legacy public ECDH/CTR format is not authenticated by itself; it must
//! never be used as a security fallback. No empty/missing-key branch.
use base64::{Engine, engine::general_purpose::STANDARD};
use openssl::{
    derive::Deriver,
    ec::{EcGroup, EcKey},
    nid::Nid,
    pkey::{PKey, Private, Public},
    symm::{Cipher, encrypt},
};
use serde::Deserialize;
use std::time::{Duration, Instant};
use zeroize::Zeroizing;
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Unarmed,
    Expired,
    Shape,
    Key,
    State,
    Go,
    Range,
    Crypto,
}
type Result<T> = std::result::Result<T, Error>;
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Status {
    state: i32,
    key: String,
    mac: String,
    #[serde(default)]
    cat_share: Option<i32>,
}
fn mac(s: &str) -> bool {
    let chunks: Vec<_> = s.split(':').collect();
    if chunks.len() != 6
        || chunks
            .iter()
            .any(|x| x.len() != 2 || !x.bytes().all(|b| b.is_ascii_hexdigit()))
    {
        return false;
    }
    let b: Vec<_> = chunks
        .iter()
        .filter_map(|x| u8::from_str_radix(x, 16).ok())
        .collect();
    b.len() == 6 && b[0] & 1 == 0 && b.iter().any(|v| *v != 0) && b != [2, 0, 0, 0, 0, 0]
}
fn key(s: &str) -> Option<PKey<Public>> {
    let (s, _) = super::base64_wire::normalize(s)?;
    if s.len() > 192 {
        return None;
    }
    let der = STANDARD.decode(s.as_bytes()).ok()?;
    if STANDARD.encode(&der) != s.as_str() {
        return None;
    }
    super::p256_spki(&der)
}
/// Non-identifying receiver STATUS report for a separately authorized READ-only
/// diagnostic. Not authorization to write or proof of recipient dialect. No
/// raw values, keys, addresses or unknown field names returned.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StatusShape {
    InvalidOrUnknown,
    NotReady,
    EmptyOrAbsentKey,
    UnrecognizedKey,
    KnownReferenceCandidate,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StatusKey {
    Unknown,
    AbsentOrNull,
    Empty,
    P256Spki,
    Unrecognized,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StatusReport {
    pub shape: StatusShape,
    pub known_schema: bool,
    pub ready: Option<bool>,
    pub key: StatusKey,
    pub mac_shape_valid: Option<bool>,
}
pub fn inspect_status_report(input: Zeroizing<Vec<u8>>) -> StatusReport {
    use StatusShape::*;
    let unknown = StatusReport {
        shape: InvalidOrUnknown,
        known_schema: false,
        ready: None,
        key: StatusKey::Unknown,
        mac_shape_valid: None,
    };
    if input.is_empty() || input.len() > 4096 {
        return unknown;
    }
    #[derive(Deserialize)]
    #[serde(rename_all = "camelCase", deny_unknown_fields)]
    struct Probe {
        state: i32,
        #[serde(default)]
        key: Option<serde_json::Value>,
        mac: String,
        #[serde(default)]
        cat_share: Option<i32>,
    }
    let Ok(d) = serde_json::from_slice::<Probe>(&input) else {
        return unknown;
    };
    let key_shape = match d.key {
        None => StatusKey::AbsentOrNull,
        Some(serde_json::Value::String(k)) if k.is_empty() => StatusKey::Empty,
        Some(serde_json::Value::String(k)) if key(&k).is_some() => StatusKey::P256Spki,
        _ => StatusKey::Unrecognized,
    };
    let valid_mac = mac(&d.mac);
    let shape = if !valid_mac || d.cat_share.is_some_and(|x| x < 0) {
        InvalidOrUnknown
    } else if d.state != 0 {
        NotReady
    } else {
        match key_shape {
            StatusKey::AbsentOrNull | StatusKey::Empty => EmptyOrAbsentKey,
            StatusKey::P256Spki => KnownReferenceCandidate,
            _ => UnrecognizedKey,
        }
    };
    StatusReport {
        shape,
        known_schema: true,
        ready: Some(d.state == 0),
        key: key_shape,
        mac_shape_valid: Some(valid_mac),
    }
}
pub fn inspect_status_shape(input: Zeroizing<Vec<u8>>) -> StatusShape {
    inspect_status_report(input).shape
}
/// Caller-provided narrow GO fields, never read from remote input. No Debug
/// or Serialize; ephemeral credentials cleared on drop where possible.
pub struct GoParameters {
    ssid: Zeroizing<String>,
    psk: Zeroizing<String>,
    mac: Zeroizing<String>,
    port: u16,
}
impl GoParameters {
    pub fn new(
        ssid: String,
        psk: String,
        mac_text: String,
        port: u16,
        verified_owned_go: bool,
    ) -> Result<Self> {
        let (ssid, psk, mac_text) = (
            Zeroizing::new(ssid),
            Zeroizing::new(psk),
            Zeroizing::new(mac_text),
        );
        if !verified_owned_go {
            return Err(Error::Go);
        }
        if !(8..=32).contains(&ssid.len())
            || !ssid.starts_with("DIRECT-")
            || ssid.chars().any(char::is_control)
            || !(8..=64).contains(&psk.len())
            || !psk.bytes().all(|b| (32..=126).contains(&b))
            || (psk.len() == 64 && !psk.bytes().all(|b| b.is_ascii_hexdigit()))
            || !mac(&mac_text)
            || port == 0
        {
            return Err(Error::Range);
        }
        Ok(Self {
            ssid,
            psk,
            mac: mac_text,
            port,
        })
    }
}
pub struct OutboundWindow {
    local: PKey<Private>,
    peer: PKey<Public>,
    peer_mac: Zeroizing<String>,
    deadline: Instant,
}
impl OutboundWindow {
    /// `explicit_public_reference` is separate from local owner approval; no
    /// generic vendor or empty-key STATUS may implicitly select this codec.
    /// `authenticated_selected_link` is external evidence, never Paired alone.
    pub fn from_status(
        input: Zeroizing<Vec<u8>>,
        explicit_owner_consent: bool,
        explicit_public_reference: bool,
        authenticated_selected_link: bool,
    ) -> Result<Self> {
        if !explicit_owner_consent || !explicit_public_reference || !authenticated_selected_link {
            return Err(Error::Unarmed);
        }
        if input.is_empty() || input.len() > 4096 {
            return Err(Error::Shape);
        }
        let d: Status = serde_json::from_slice(&input).map_err(|_| Error::Shape)?;
        if d.state != 0 {
            return Err(Error::State);
        }
        if !mac(&d.mac) || d.cat_share.is_some_and(|x| x < 0) {
            return Err(Error::Range);
        }
        let peer = key(&d.key).ok_or(Error::Key)?;
        let group = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).map_err(|_| Error::Crypto)?;
        let local = PKey::from_ec_key(EcKey::generate(&group).map_err(|_| Error::Crypto)?)
            .map_err(|_| Error::Crypto)?;
        if local.public_eq(&peer) {
            return Err(Error::Key);
        }
        Ok(Self {
            local,
            peer,
            peer_mac: Zeroizing::new(d.mac),
            deadline: Instant::now() + Duration::from_secs(30),
        })
    }
    /// Consumes the STATUS window; caller revalidates same authenticated LE
    /// link and the same verified GO just before passing the bytes privately
    /// to WriteValue(type=request). Cannot fall back to plaintext.
    pub fn seal(
        self,
        go: GoParameters,
        sender_id: &str,
        link_still_authenticated: bool,
        go_still_owned: bool,
    ) -> Result<Zeroizing<Vec<u8>>> {
        if !link_still_authenticated || !go_still_owned {
            return Err(Error::Unarmed);
        }
        if Instant::now() >= self.deadline {
            return Err(Error::Expired);
        }
        if go.mac.eq_ignore_ascii_case(&self.peer_mac)
            || sender_id.is_empty()
            || sender_id.len() > 64
            || !sender_id
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
        {
            return Err(Error::Range);
        }
        let mut d = Deriver::new(&self.local).map_err(|_| Error::Crypto)?;
        d.set_peer(&self.peer).map_err(|_| Error::Crypto)?;
        let shared = Zeroizing::new(d.derive_to_vec().map_err(|_| Error::Crypto)?);
        if shared.len() != 32 {
            return Err(Error::Crypto);
        };
        let field = |v: &str| -> Result<Zeroizing<String>> {
            let out = Zeroizing::new(
                encrypt(
                    Cipher::aes_256_ctr(),
                    &shared,
                    Some(b"0102030405060708"),
                    v.as_bytes(),
                )
                .map_err(|_| Error::Crypto)?,
            );
            if out.len() != v.len() {
                return Err(Error::Crypto);
            }
            Ok(Zeroizing::new(STANDARD.encode(&*out)))
        };
        let (ssid, psk, mac) = (field(&go.ssid)?, field(&go.psk)?, field(&go.mac)?);
        let public = STANDARD.encode(self.local.public_key_to_der().map_err(|_| Error::Crypto)?);
        // Serialize through borrow-only structure, not a value-tree retaining
        // additional credential copies. All fields except port encrypted.
        #[derive(serde::Serialize)]
        #[serde(rename_all = "camelCase")]
        struct Envelope<'a> {
            id: &'a str,
            ssid: &'a str,
            psk: &'a str,
            mac: &'a str,
            port: u16,
            key: &'a str,
        }
        let bytes = Zeroizing::new(
            serde_json::to_vec(&Envelope {
                id: sender_id,
                ssid: &ssid,
                psk: &psk,
                mac: &mac,
                port: go.port,
                key: &public,
            })
            .map_err(|_| Error::Shape)?,
        );
        if bytes.len() > 4096 || Instant::now() >= self.deadline {
            return Err(Error::Expired);
        }
        Ok(bytes)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::mta_reference::AuthGattWindow;
    fn fixture() -> (AuthGattWindow, Zeroizing<Vec<u8>>) {
        let r = AuthGattWindow::begin(true).unwrap();
        let s = serde_json::json!({"state":0,"key":STANDARD.encode(r.public_der()),"mac":"12:34:56:78:9a:bc","catShare":1});
        (r, Zeroizing::new(serde_json::to_vec(&s).unwrap()))
    }
    fn go() -> GoParameters {
        GoParameters::new(
            "DIRECT-fixture".into(),
            "fixture-password".into(),
            "02:11:22:33:44:55".into(),
            32145,
            true,
        )
        .unwrap()
    }
    #[test]
    fn actual_sender_encoder_existing_receiver_decrypt_exact() {
        let (r, s) = fixture();
        let w = OutboundWindow::from_status(s, true, true, true).unwrap();
        let encrypted = w.seal(go(), "fixture", true, true).unwrap();
        assert!(
            !encrypted
                .windows(b"fixture-password".len())
                .any(|b| b == b"fixture-password")
        );
        let p = r.decode(true, encrypted).unwrap();
        assert_eq!(p.ssid(), "DIRECT-fixture");
        assert_eq!(p.psk(), "fixture-password");
        assert_eq!(p.mac(), "02:11:22:33:44:55");
        assert_eq!(p.port(), 32145);
    }
    #[test]
    fn no_unknown_empty_or_unselected_dialect() {
        for input in [
            r#"{"state":0,"key":"","mac":"12:34:56:78:9a:bc"}"#,
            r#"{"state":0,"key":null,"mac":"12:34:56:78:9a:bc"}"#,
            r#"{"state":0,"key":"x","mac":"12:34:56:78:9a:bc","freq":2412}"#,
            r#"{"state":0,"state":0,"key":"x","mac":"12:34:56:78:9a:bc"}"#,
        ] {
            assert!(
                OutboundWindow::from_status(
                    Zeroizing::new(input.as_bytes().to_vec()),
                    true,
                    true,
                    true
                )
                .is_err()
            )
        }
        for gate in [
            (false, true, true),
            (true, false, true),
            (true, true, false),
        ] {
            let (_, s) = fixture();
            assert!(matches!(
                OutboundWindow::from_status(s, gate.0, gate.1, gate.2),
                Err(Error::Unarmed)
            ));
        }
    }
    #[test]
    fn go_ownership_loss_and_invalid_mac_rejected() {
        assert!(matches!(
            GoParameters::new(
                "DIRECT-fixture".into(),
                "password".into(),
                "02:00:00:00:00:00".into(),
                1,
                true
            ),
            Err(Error::Range)
        ));
        assert!(matches!(
            GoParameters::new(
                "DIRECT-fixture".into(),
                "password".into(),
                "02:00:00:00:00:01".into(),
                1,
                false
            ),
            Err(Error::Go)
        ));
        for gate in [(false, true), (true, false)] {
            let (_, s) = fixture();
            let w = OutboundWindow::from_status(s, true, true, true).unwrap();
            assert!(matches!(
                w.seal(go(), "fixture", gate.0, gate.1),
                Err(Error::Unarmed)
            ));
        }
    }
    #[test]
    fn anonymous_status_diagnostic_never_selects_unknown_or_empty_key() {
        let (_, v) = fixture();
        assert_eq!(
            inspect_status_shape(v),
            StatusShape::KnownReferenceCandidate
        );
        for (s, want) in [
            (
                r#"{"state":0,"key":"","mac":"12:34:56:78:9a:bc"}"#,
                StatusShape::EmptyOrAbsentKey,
            ),
            (
                r#"{"state":0,"key":"x","mac":"12:34:56:78:9a:bc"}"#,
                StatusShape::UnrecognizedKey,
            ),
            (
                r#"{"state":0,"key":"x","mac":"12:34:56:78:9a:bc","freq":2412}"#,
                StatusShape::InvalidOrUnknown,
            ),
        ] {
            assert_eq!(
                inspect_status_shape(Zeroizing::new(s.as_bytes().to_vec())),
                want
            );
        }
    }
}
