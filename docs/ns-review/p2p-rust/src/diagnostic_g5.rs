//! Never accept writes. Distinguish framing/syntax from field shape with
//! borrowed RawValue. No real data, network or GATT entry point.
use super::{b64_shape, p256_spki};
use serde::{
    Deserialize,
    de::{self, MapAccess, Visitor},
};
use serde_json::value::RawValue;
use zeroize::Zeroizing;

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum Stage {
    TooLargeOrEmpty,
    InvalidLocalPublicKey,
    NotUtf8,
    JsonIncomplete,
    JsonMalformed,
    JsonNonObject,
    JsonObjectSchemaMismatch,
    JsonObjectReferenceShape,
}
#[derive(Debug, PartialEq, Eq)]
pub struct Report {
    pub stage: Stage,
    pub key_member_present: bool,
    pub public_key_valid: bool,
    pub ciphertext_shape: bool,
    pub unknown_fields: bool,
    pub prefixed_json_candidate: bool,
}
impl Report {
    fn empty(stage: Stage) -> Self {
        Self {
            stage,
            key_member_present: false,
            public_key_valid: false,
            ciphertext_shape: false,
            unknown_fields: false,
            prefixed_json_candidate: false,
        }
    }
}
#[derive(Default)]
struct Outer<'a> {
    id: Option<&'a RawValue>,
    ssid: Option<&'a RawValue>,
    psk: Option<&'a RawValue>,
    mac: Option<&'a RawValue>,
    port: Option<&'a RawValue>,
    key: Option<&'a RawValue>,
    cat_share: Option<&'a RawValue>,
    unknown: bool,
    duplicate: bool,
}
impl<'de> Deserialize<'de> for Outer<'de> {
    fn deserialize<D: de::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> Visitor<'de> for V {
            type Value = Outer<'de>;
            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("bounded object")
            }
            fn visit_map<M: MapAccess<'de>>(self, mut m: M) -> Result<Self::Value, M::Error> {
                let mut e = Outer::default();
                while let Some(name) = m.next_key::<&str>()? {
                    // Borrow lexical value exactly, never decode unknown fields.
                    let v = m.next_value::<&RawValue>()?;
                    let slot = match name {
                        "id" => &mut e.id,
                        "ssid" => &mut e.ssid,
                        "psk" => &mut e.psk,
                        "mac" => &mut e.mac,
                        "port" => &mut e.port,
                        "key" => &mut e.key,
                        "catShare" => &mut e.cat_share,
                        _ => {
                            e.unknown = true;
                            continue;
                        }
                    };
                    if slot.is_some() {
                        e.duplicate = true;
                    } else {
                        *slot = Some(v);
                    }
                }
                Ok(e)
            }
        }
        d.deserialize_map(V)
    }
}
fn string(raw: Option<&RawValue>) -> Option<&str> {
    serde_json::from_str::<&str>(raw?.get()).ok()
}
fn optional_string(raw: Option<&RawValue>) -> bool {
    raw.is_none()
        || raw.is_some_and(|v| {
            v.get() == "null" || string(Some(v)).is_some_and(|s| !s.is_empty() && s.len() <= 128)
        })
}
pub fn classify_callback(raw: Zeroizing<Vec<u8>>, local_public_der: &[u8]) -> Report {
    if raw.is_empty() || raw.len() > 4096 {
        return Report::empty(Stage::TooLargeOrEmpty);
    }
    if p256_spki(local_public_der).is_none() {
        return Report::empty(Stage::InvalidLocalPublicKey);
    }
    // A short leading binary prefix may explain strict-format rejection.
    // This is diagnostic only, never an accepted wire frame. Do not output
    // prefix bytes, count, field names or values.
    if let Some(index) = raw.iter().take(17).position(|v| *v == b'{') {
        if index > 0 && raw[..index].iter().any(|v| !matches!(v,b' '|b'\r'|b'\n'|b'\t')) {
            if let Ok(tail) = std::str::from_utf8(&raw[index..]) {
                if serde_json::from_str::<&RawValue>(tail).is_ok() {
                    let mut report = classify_json(tail, local_public_der);
                    report.prefixed_json_candidate = true;
                    return report;
                }
            }
        }
    }
    let Ok(s) = std::str::from_utf8(&raw) else {
        return Report::empty(Stage::NotUtf8);
    };
    classify_json(s, local_public_der)
}

fn classify_json(s: &str, local_public_der:&[u8])->Report {
    // Validate one complete JSON value to separate EOF/lexical failure from
    // schema mismatches. A syntactically complete object is not proof the
    // remote intended it as a complete authenticated frame.
    let full = match serde_json::from_str::<&RawValue>(s) {
        Ok(v) => v,
        Err(e) => {
            return Report::empty(if e.is_eof() {
                Stage::JsonIncomplete
            } else {
                Stage::JsonMalformed
            });
        }
    };
    if !full.get().starts_with('{') {
        return Report::empty(Stage::JsonNonObject);
    }
    let Ok(e) = serde_json::from_str::<Outer<'_>>(full.get()) else {
        return Report::empty(Stage::JsonObjectSchemaMismatch);
    };
    let mut report = Report::empty(Stage::JsonObjectSchemaMismatch);
    report.key_member_present = e.key.is_some();
    report.unknown_fields = e.unknown;
    report.public_key_valid = string(e.key)
        .and_then(|v| b64_shape(v, 128))
        .is_some_and(|v| v.as_slice() != local_public_der && p256_spki(&v).is_some());
    report.ciphertext_shape = [(e.ssid, 32), (e.psk, 64), (e.mac, 32)]
        .iter()
        .all(|(v, n)| string(*v).is_some_and(|x| b64_shape(x, *n).is_some()));
    let valid_port = e
        .port
        .and_then(|v| serde_json::from_str::<u16>(v.get()).ok())
        .is_some_and(|p| p > 0);
    let valid_version = e.cat_share.is_none_or(|v| {
        v.get() == "null"
            || serde_json::from_str::<u32>(v.get())
                .ok()
                .is_some_and(|n| n <= i32::MAX as u32)
    });
    if !e.duplicate
        && !e.unknown
        && valid_port
        && valid_version
        && optional_string(e.id)
        && report.public_key_valid
        && report.ciphertext_shape
    {
        report.stage = Stage::JsonObjectReferenceShape;
    }
    report
}

#[cfg(test)]
mod tests {
    use super::*;
    use base64::{Engine, engine::general_purpose::STANDARD};
    use openssl::{
        ec::{EcGroup, EcKey},
        nid::Nid,
        pkey::PKey,
    };
    fn key() -> Vec<u8> {
        PKey::from_ec_key(
            EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap(),
        )
        .unwrap()
        .public_key_to_der()
        .unwrap()
    }
    fn report(s: &str) -> Report {
        classify_callback(Zeroizing::new(s.as_bytes().to_vec()), &key())
    }
    #[test]
    fn partial_and_binary_do_not_imply_absent_fields() {
        assert_eq!(report(r#"{"key":"prefix"#).stage, Stage::JsonIncomplete);
        assert_eq!(
            classify_callback(Zeroizing::new(vec![0xff, 0xfe]), &key()).stage,
            Stage::NotUtf8
        );
        assert_eq!(report("garbage").stage, Stage::JsonMalformed);
        assert_eq!(report("[]").stage, Stage::JsonNonObject);
    }
    #[test]
    fn isolated_fields_survive_wrong_port_type() {
        let peer = STANDARD.encode(key());
        let s = format!(
            r#"{{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":"wrong","key":"{peer}","fixture-extension":{{"discard":[1,2]}}}}"#
        );
        let r = report(&s);
        assert_eq!(r.stage, Stage::JsonObjectSchemaMismatch);
        assert!(
            r.key_member_present && r.public_key_valid && r.ciphertext_shape && r.unknown_fields
        );
    }
    #[test]
    fn null_member_is_present_not_valid() {
        let r = report(r#"{"key":null,"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1}"#);
        assert!(r.key_member_present && !r.public_key_valid && r.ciphertext_shape);
        assert_eq!(r.stage, Stage::JsonObjectSchemaMismatch);
    }
    #[test]
    fn complete_reference_still_not_transfer() {
        let peer = STANDARD.encode(key());
        let s = format!(r#"{{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1,"key":"{peer}"}}"#);
        let r = report(&s);
        assert_eq!(r.stage, Stage::JsonObjectReferenceShape);
        assert!(
            r.key_member_present && r.public_key_valid && r.ciphertext_shape && !r.unknown_fields
        );
    }
    #[test]
    fn bounded_prefix_only_produces_diagnostic() {
        let peer = STANDARD.encode(key());
        let s = format!(r#"{{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1,"key":"{peer}"}}"#);
        let mut input = vec![0xff,0x11,0x00];
        input.extend_from_slice(s.as_bytes());
        let r = classify_callback(Zeroizing::new(input), &key());
        assert!(r.prefixed_json_candidate);
        assert_eq!(r.stage, Stage::JsonObjectReferenceShape);
        let mut too_long = vec![0xff;17]; too_long.extend_from_slice(s.as_bytes());
        let r=classify_callback(Zeroizing::new(too_long),&key());
        assert!(!r.prefixed_json_candidate);
        assert_eq!(r.stage,Stage::NotUtf8);
    }
    #[test]
    fn duplicate_rejects_stage() {
        let peer = STANDARD.encode(key());
        let s = format!(
            r#"{{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1,"port":2,"key":"{peer}"}}"#
        );
        assert_eq!(report(&s).stage, Stage::JsonObjectSchemaMismatch);
    }
    #[test]
    fn every_truncated_prefix_of_valid_object_is_incomplete_or_malformed() {
        let peer = STANDARD.encode(key());
        let s = format!(r#"{{"ssid":"AQID","psk":"BAUG","mac":"BwgJ","port":1,"key":"{peer}"}}"#);
        // Purely synthetic demonstration: a transport fragment gives no
        // reliable field evidence, even if the rest of the message exists.
        for n in 1..s.len() {
            let r = report(&s[..n]);
            assert!(matches!(
                r.stage,
                Stage::JsonIncomplete | Stage::JsonMalformed
            ));
        }
    }
}
