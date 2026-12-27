//! Offline diagnostic for public-key *representations*, not authentication.
//! No radio, decoder for network credentials, logging, or live-mode entry point.
use base64::{
    Engine,
    engine::general_purpose::{STANDARD, STANDARD_NO_PAD, URL_SAFE, URL_SAFE_NO_PAD},
};
use openssl::{
    bn::BigNumContext,
    ec::{EcGroup, EcKey, EcPoint, PointConversionForm},
    nid::Nid,
    pkey::{PKey, Public},
};
use serde_json::value::RawValue;
use zeroize::Zeroizing;
#[derive(Debug, PartialEq, Eq)]
pub enum KeyFormat {
    Missing,
    Null,
    OtherType,
    Unrecognized,
    Reflected,
    Spki,
    Sec1,
}
fn sec1(bytes: &[u8]) -> Option<PKey<Public>> {
    let kind = match (bytes.len(), bytes.first()?) {
        (33, 2 | 3) => PointConversionForm::COMPRESSED,
        (65, 4) => PointConversionForm::UNCOMPRESSED,
        _ => return None,
    };
    let g = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).ok()?;
    let mut c = BigNumContext::new().ok()?;
    let p = EcPoint::from_bytes(&g, bytes, &mut c).ok()?;
    if p.is_infinity(&g)
        || !p.is_on_curve(&g, &mut c).ok()?
        || p.to_bytes(&g, kind, &mut c).ok()? != bytes
    {
        return None;
    }
    let k = EcKey::from_public_key(&g, &p).ok()?;
    k.check_key().ok()?;
    PKey::from_ec_key(k).ok()
}
/// Only classify the allowlisted key field of a synthetic fixture. Even a
/// recognized encoding does not authenticate the peer or confer trust.
pub fn classify(raw: Option<&RawValue>, local_der: &[u8]) -> KeyFormat {
    let Some(local) = super::p256_spki(local_der) else {
        return KeyFormat::Unrecognized;
    };
    let Some(r) = raw else {
        return KeyFormat::Missing;
    };
    let v = r.get();
    if v == "null" {
        return KeyFormat::Null;
    }
    if !v.starts_with('"') {
        return KeyFormat::OtherType;
    }
    if v.len() > 1024 {
        return KeyFormat::Unrecognized;
    }
    let Ok(s) = serde_json::from_str::<String>(v) else {
        return KeyFormat::Unrecognized;
    };
    let s = Zeroizing::new(s);
    if s.len() > 192 {
        return KeyFormat::Unrecognized;
    }
    for codec in [&STANDARD, &STANDARD_NO_PAD, &URL_SAFE, &URL_SAFE_NO_PAD] {
        let Ok(b) = codec.decode(s.as_bytes()).map(Zeroizing::new) else {
            continue;
        };
        if b.len() > 128 || Zeroizing::new(codec.encode(&*b)).as_str() != s.as_str() {
            continue;
        }
        let Some((k, kind)) = super::p256_spki(&b)
            .map(|k| (k, KeyFormat::Spki))
            .or_else(|| sec1(&b).map(|k| (k, KeyFormat::Sec1)))
        else {
            continue;
        };
        return if local.public_eq(&k) {
            KeyFormat::Reflected
        } else {
            kind
        };
    }
    KeyFormat::Unrecognized
}
#[cfg(test)]
mod tests {
    use super::*;
    fn fresh() -> (Vec<u8>, Vec<u8>) {
        let g = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap();
        let k = EcKey::generate(&g).unwrap();
        let mut c = BigNumContext::new().unwrap();
        let p = k
            .public_key()
            .to_bytes(&g, PointConversionForm::UNCOMPRESSED, &mut c)
            .unwrap();
        (
            PKey::from_ec_key(k).unwrap().public_key_to_der().unwrap(),
            p,
        )
    }
    fn probe(s: &str, local: &[u8]) -> KeyFormat {
        classify(Some(serde_json::from_str(s).unwrap()), local)
    }
    #[test]
    fn binding_not_textual() {
        let (l, p) = fresh();
        assert_eq!(
            probe(&format!("\"{}\"", URL_SAFE_NO_PAD.encode(p)), &l),
            KeyFormat::Reflected
        )
    }
    #[test]
    fn json_escaped_key_text() {
        let (l, _) = fresh();
        let (k, _) = fresh();
        let s = STANDARD.encode(k);
        let esc = format!("\"\\u{:04x}{}\"", s.as_bytes()[0], &s[1..]);
        assert!(serde_json::from_str::<&str>(&esc).is_err());
        assert_eq!(probe(&esc, &l), KeyFormat::Spki)
    }
    #[test]
    fn independent_sec1() {
        let (l, _) = fresh();
        let (_, p) = fresh();
        assert_eq!(
            probe(&format!("\"{}\"", URL_SAFE_NO_PAD.encode(p)), &l),
            KeyFormat::Sec1
        )
    }
    #[test]
    fn exceptions_not_accepted() {
        let (l, _) = fresh();
        for (s, k) in [
            ("null", KeyFormat::Null),
            ("{}", KeyFormat::OtherType),
            ("\"not a public key\"", KeyFormat::Unrecognized),
        ] {
            assert_eq!(probe(s, &l), k)
        }
        assert_eq!(classify(None, &l), KeyFormat::Missing)
    }
}
