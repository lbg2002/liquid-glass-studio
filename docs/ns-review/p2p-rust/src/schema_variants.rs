//! Bounded diagnostic only, never a protocol acceptance or a decryption path.
//! Output consists exclusively of fixed enums; no unknown names or values.
use base64::{
    Engine,
    engine::general_purpose::{STANDARD, STANDARD_NO_PAD, URL_SAFE, URL_SAFE_NO_PAD},
};
use openssl::{
    bn::BigNumContext,
    ec::{EcGroup, EcKey, EcPoint},
    nid::Nid,
    pkey::{Id, PKey, Public},
};
use serde::{
    Deserialize,
    de::{self, MapAccess, Visitor},
};
use serde_json::value::RawValue;
use zeroize::Zeroizing;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LengthBucket {
    Empty,
    UpTo32,
    UpTo64,
    UpTo128,
    UpTo192,
    UpTo384,
    Over384,
}
fn bucket(n: usize) -> LengthBucket {
    use LengthBucket::*;
    match n {
        0 => Empty,
        1..=32 => UpTo32,
        33..=64 => UpTo64,
        65..=128 => UpTo128,
        129..=192 => UpTo192,
        193..=384 => UpTo384,
        _ => Over384,
    }
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ValueType {
    Missing,
    Null,
    String,
    Array,
    Object,
    Number,
    Boolean,
    Other,
}
fn kind(v: Option<&RawValue>) -> ValueType {
    use ValueType::*;
    match v.and_then(|r| r.get().as_bytes().first()).copied() {
        None => Missing,
        Some(b'n') => Null,
        Some(b'"') => String,
        Some(b'[') => Array,
        Some(b'{') => Object,
        Some(b'-' | b'0'..=b'9') => Number,
        Some(b't' | b'f') => Boolean,
        _ => Other,
    }
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Encoding {
    NotString,
    Empty,
    Standard,
    StandardNoPad,
    UrlSafe,
    UrlSafeNoPad,
    AndroidDefaultLf,
    AndroidDefaultCrlf,
    Hex,
    PublicPem,
    Unrecognized,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PublicKind {
    None,
    P256Spki,
    P256Sec1,
    P256XY,
    OtherEcCurve,
    X25519,
    Ed25519,
    OtherSpki,
    Reflected,
    Unrecognized,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct KeyReport {
    pub value_type: ValueType,
    pub length: LengthBucket,
    pub encoding: Encoding,
    pub public_kind: PublicKind,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FieldReport {
    pub value_type: ValueType,
    pub encoding: Encoding,
    pub length: LengthBucket,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Report {
    pub key: KeyReport,
    pub ssid: FieldReport,
    pub psk: FieldReport,
    pub mac: FieldReport,
    pub port_type: ValueType,
    pub id_type: ValueType,
    pub cat_share_type: ValueType,
    pub unknown: bool,
    pub duplicate_known: bool,
}

/// Canonical Android DEFAULT wraps encoded quadruplets every 76 chars and
/// appends a newline even to a nonempty short string. Only exact layout is
/// recognized. Reject mixed newline style, empty/interior short lines, spaces.
fn wrapped(s: &str, separator: &str) -> Option<Zeroizing<String>> {
    if !s.ends_with(separator) {
        return None;
    }
    let mut out = Zeroizing::new(String::new());
    let mut lines = s.strip_suffix(separator)?.split(separator).peekable();
    while let Some(line) = lines.next() {
        if line.is_empty()
            || line.len() > 76
            || (lines.peek().is_some() && line.len() != 76)
            || !line.is_ascii()
            || line.bytes().any(|c| c.is_ascii_whitespace())
        {
            return None;
        }
        out.push_str(line);
    }
    (!out.is_empty()).then_some(out)
}
fn canonical_codec(s: &str, codec: &base64::engine::GeneralPurpose) -> Option<Zeroizing<Vec<u8>>> {
    let b = Zeroizing::new(codec.decode(s.as_bytes()).ok()?);
    if b.is_empty() || b.len() > 384 || Zeroizing::new(codec.encode(&*b)).as_str() != s {
        return None;
    }
    Some(b)
}
fn public_bytes(s: &str) -> Vec<(Encoding, Zeroizing<Vec<u8>>)> {
    // A string may be lexical hex and also lexical base64, so candidate key
    // parse success determines encoding. Never print undecoded inputs.
    let mut candidates = Vec::new();
    for (enc, codec) in [
        (Encoding::Standard, &STANDARD),
        (Encoding::StandardNoPad, &STANDARD_NO_PAD),
        (Encoding::UrlSafe, &URL_SAFE),
        (Encoding::UrlSafeNoPad, &URL_SAFE_NO_PAD),
    ] {
        if let Some(bytes) = canonical_codec(s, codec) {
            candidates.push((enc, bytes));
        }
    }
    for (enc, separator) in [
        (Encoding::AndroidDefaultLf, "\n"),
        (Encoding::AndroidDefaultCrlf, "\r\n"),
    ] {
        if let Some(compact) = wrapped(s, separator) {
            if let Some(bytes) = canonical_codec(&compact, &STANDARD) {
                candidates.push((enc, bytes));
            }
        }
    }
    if s.len() >= 2
        && s.len() % 2 == 0
        && s.len() <= 768
        && s.bytes().all(|b| b.is_ascii_hexdigit())
    {
        let mut bytes = Zeroizing::new(Vec::with_capacity(s.len() / 2));
        for pair in s.as_bytes().chunks_exact(2) {
            let n = |x| match x {
                b'0'..=b'9' => x - b'0',
                b'a'..=b'f' => x - b'a' + 10,
                b'A'..=b'F' => x - b'A' + 10,
                _ => 0,
            };
            bytes.push(n(pair[0]) * 16 + n(pair[1]));
        }
        candidates.push((Encoding::Hex, bytes));
    }
    // Restrict to public-key PEM and bounded canonical target; never accept
    // private PEM or arbitrary unknown encodings.
    if s.starts_with("-----BEGIN PUBLIC KEY-----")
        && s.trim_end_matches(['\r', '\n'])
            .ends_with("-----END PUBLIC KEY-----")
    {
        if let Ok(k) = PKey::public_key_from_pem(s.as_bytes()) {
            if let Ok(der) = k.public_key_to_der() {
                if der.len() <= 384 {
                    candidates.push((Encoding::PublicPem, Zeroizing::new(der)));
                }
            }
        }
    }
    candidates
}
fn p256_point(bytes: &[u8]) -> Option<PKey<Public>> {
    let group = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).ok()?;
    let mut ctx = BigNumContext::new().ok()?;
    let p = EcPoint::from_bytes(&group, bytes, &mut ctx).ok()?;
    if p.is_infinity(&group) || !p.is_on_curve(&group, &mut ctx).ok()? {
        return None;
    }
    let ec = EcKey::from_public_key(&group, &p).ok()?;
    ec.check_key().ok()?;
    PKey::from_ec_key(ec).ok()
}
fn public_kind(bytes: &[u8], local: &PKey<Public>) -> PublicKind {
    use PublicKind::*;
    if let Ok(k) = PKey::public_key_from_der(bytes) {
        if k.public_key_to_der().ok().as_deref() != Some(bytes) {
            return Unrecognized;
        }
        if k.public_eq(local) {
            return Reflected;
        }
        return match k.id() {
            Id::EC => {
                match k.ec_key().ok().and_then(|e| {
                    e.check_key().ok()?;
                    e.group().curve_name()
                }) {
                    Some(Nid::X9_62_PRIME256V1) => P256Spki,
                    Some(_) => OtherEcCurve,
                    std::option::Option::None => Unrecognized,
                }
            }
            Id::X25519 => X25519,
            Id::ED25519 => Ed25519,
            _ => OtherSpki,
        };
    }
    if matches!(
        (bytes.len(), bytes.first()),
        (33, Some(2 | 3)) | (65, Some(4))
    ) {
        if let Some(k) = p256_point(bytes) {
            return if k.public_eq(local) {
                Reflected
            } else {
                P256Sec1
            };
        }
    }
    if bytes.len() == 64 {
        let mut sec = Zeroizing::new(vec![4]);
        sec.extend_from_slice(bytes);
        if let Some(k) = p256_point(&sec) {
            return if k.public_eq(local) {
                Reflected
            } else {
                P256XY
            };
        }
    }
    Unrecognized
}
fn key_report(raw: Option<&RawValue>, local: &PKey<Public>) -> KeyReport {
    let mut r = KeyReport {
        value_type: kind(raw),
        length: LengthBucket::Empty,
        encoding: Encoding::NotString,
        public_kind: PublicKind::None,
    };
    let Some(raw) = raw else {
        return r;
    };
    if r.value_type != ValueType::String {
        return r;
    }
    r.encoding = Encoding::Unrecognized;
    r.public_kind = PublicKind::Unrecognized;
    let Ok(s) = serde_json::from_str::<String>(raw.get()) else {
        return r;
    };
    let s = Zeroizing::new(s);
    r.length = bucket(s.len());
    if s.is_empty() {
        r.encoding = Encoding::Empty;
        return r;
    }
    if s.len() > 1024 {
        return r;
    }
    let candidates = public_bytes(&s);
    if let Some((encoding, _)) = candidates.first() {
        r.encoding = *encoding;
    }
    for (encoding, bytes) in candidates {
        let k = public_kind(&bytes, local);
        if k != PublicKind::Unrecognized {
            r.encoding = encoding;
            r.public_kind = k;
            break;
        }
    }
    r
}
/// Lexical check only: no conversion of network credential data to bytes.
fn lex(s: &str, url: bool, padded: bool, max: usize) -> bool {
    let b = s.as_bytes();
    if b.is_empty() {
        return false;
    }
    let val = |c| match c {
        b'A'..=b'Z' => Some(c - b'A'),
        b'a'..=b'z' => Some(c - b'a' + 26),
        b'0'..=b'9' => Some(c - b'0' + 52),
        b'+' if !url => Some(62),
        b'/' if !url => Some(63),
        b'-' if url => Some(62),
        b'_' if url => Some(63),
        _ => None,
    };
    let pad = b.iter().rev().take_while(|c| **c == b'=').count();
    if pad > 2 || (!padded && pad != 0) || (padded && b.len() % 4 != 0) || b.len() == pad {
        return false;
    }
    let data = &b[..b.len() - pad];
    let rem = data.len() % 4;
    if rem == 1
        || !data.iter().all(|c| val(*c).is_some())
        || (padded && pad != ((4 - rem) % 4))
        || data.len() * 6 / 8 > max
    {
        return false;
    }
    let last = val(*data.last().unwrap()).unwrap();
    match rem {
        2 => last & 15 == 0,
        3 => last & 3 == 0,
        _ => true,
    }
}
fn field(raw: Option<&RawValue>, max: usize) -> FieldReport {
    let mut r = FieldReport {
        value_type: kind(raw),
        encoding: Encoding::NotString,
        length: LengthBucket::Empty,
    };
    let Some(raw) = raw else {
        return r;
    };
    if r.value_type != ValueType::String {
        return r;
    }
    r.encoding = Encoding::Unrecognized;
    let Ok(s) = serde_json::from_str::<String>(raw.get()) else {
        return r;
    };
    let s = Zeroizing::new(s);
    r.length = bucket(s.len());
    if s.is_empty() {
        r.encoding = Encoding::Empty;
        return r;
    }
    for (e, url, pad) in [
        (Encoding::Standard, false, true),
        (Encoding::StandardNoPad, false, false),
        (Encoding::UrlSafe, true, true),
        (Encoding::UrlSafeNoPad, true, false),
    ] {
        if lex(&s, url, pad, max) {
            r.encoding = e;
            return r;
        }
    }
    for (e, sep) in [
        (Encoding::AndroidDefaultLf, "\n"),
        (Encoding::AndroidDefaultCrlf, "\r\n"),
    ] {
        if wrapped(&s, sep).is_some_and(|v| lex(&v, false, true, max)) {
            r.encoding = e;
            return r;
        }
    }
    if s.len() % 2 == 0 && s.len() / 2 <= max && s.bytes().all(|b| b.is_ascii_hexdigit()) {
        r.encoding = Encoding::Hex;
    }
    r
}
#[derive(Default)]
struct Envelope<'a> {
    key: Option<&'a RawValue>,
    ssid: Option<&'a RawValue>,
    psk: Option<&'a RawValue>,
    mac: Option<&'a RawValue>,
    port: Option<&'a RawValue>,
    id: Option<&'a RawValue>,
    version: Option<&'a RawValue>,
    unknown: bool,
    duplicate: bool,
}
impl<'de> Deserialize<'de> for Envelope<'de> {
    fn deserialize<D: de::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> Visitor<'de> for V {
            type Value = Envelope<'de>;
            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("bounded map")
            }
            fn visit_map<M: MapAccess<'de>>(self, mut m: M) -> Result<Self::Value, M::Error> {
                let mut e = Envelope::default();
                while let Some(name) = m.next_key::<String>()? {
                    let name = Zeroizing::new(name);
                    let x = m.next_value::<&RawValue>()?;
                    let slot = match name.as_str() {
                        "key" => &mut e.key,
                        "ssid" => &mut e.ssid,
                        "psk" => &mut e.psk,
                        "mac" => &mut e.mac,
                        "port" => &mut e.port,
                        "id" => &mut e.id,
                        "catShare" => &mut e.version,
                        _ => {
                            e.unknown = true;
                            continue;
                        }
                    };
                    if slot.is_some() {
                        e.duplicate = true;
                    } else {
                        *slot = Some(x);
                    }
                }
                Ok(e)
            }
        }
        d.deserialize_map(V)
    }
}
pub fn inspect(input: Zeroizing<Vec<u8>>, local_der: &[u8]) -> Option<Report> {
    if input.is_empty() || input.len() > 4096 {
        return None;
    }
    let local = super::p256_spki(local_der)?;
    let e: Envelope<'_> = serde_json::from_slice(&input).ok()?;
    Some(Report {
        key: key_report(e.key, &local),
        ssid: field(e.ssid, 32),
        psk: field(e.psk, 64),
        mac: field(e.mac, 32),
        port_type: kind(e.port),
        id_type: kind(e.id),
        cat_share_type: kind(e.version),
        unknown: e.unknown,
        duplicate_known: e.duplicate,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn key(n: Nid) -> PKey<openssl::pkey::Private> {
        PKey::from_ec_key(EcKey::generate(&EcGroup::from_curve_name(n).unwrap()).unwrap()).unwrap()
    }
    fn report(key_text: serde_json::Value) -> Report {
        let local = key(Nid::X9_62_PRIME256V1).public_key_to_der().unwrap();
        let v = serde_json::json!({"key":key_text,"ssid":"QUJD\n","psk":"QUJDRA==\r\n","mac":[],"fixture-extension":{"irrelevant":1},"port":1});
        inspect(Zeroizing::new(v.to_string().into_bytes()), &local).unwrap()
    }
    #[test]
    fn exact_android_default_and_per_field_categories() {
        let k = key(Nid::X9_62_PRIME256V1);
        let b = STANDARD.encode(k.public_key_to_der().unwrap());
        for (sep, enc) in [
            ("\n", Encoding::AndroidDefaultLf),
            ("\r\n", Encoding::AndroidDefaultCrlf),
        ] {
            let wrapped = b
                .as_bytes()
                .chunks(76)
                .map(|s| std::str::from_utf8(s).unwrap())
                .collect::<Vec<_>>()
                .join(sep)
                + sep;
            let r = report(serde_json::json!(wrapped));
            assert_eq!(r.key.encoding, enc);
            assert_eq!(r.key.public_kind, PublicKind::P256Spki);
            assert_eq!(r.ssid.encoding, Encoding::AndroidDefaultLf);
            assert_eq!(r.psk.encoding, Encoding::AndroidDefaultCrlf);
            assert_eq!(r.mac.value_type, ValueType::Array);
            assert!(r.unknown);
        }
    }
    #[test]
    fn different_curve_hex_raw_and_pem() {
        let k = key(Nid::SECP384R1);
        assert_eq!(
            report(serde_json::json!(
                STANDARD.encode(k.public_key_to_der().unwrap())
            ))
            .key
            .public_kind,
            PublicKind::OtherEcCurve
        );
        let k = key(Nid::X9_62_PRIME256V1);
        let der = k.public_key_to_der().unwrap();
        let hex = der.iter().map(|b| format!("{b:02x}")).collect::<String>();
        let r = report(serde_json::json!(hex));
        assert_eq!(r.key.encoding, Encoding::Hex);
        assert_eq!(r.key.public_kind, PublicKind::P256Spki);
        let r = report(serde_json::json!(
            String::from_utf8(k.public_key_to_pem().unwrap()).unwrap()
        ));
        assert_eq!(r.key.encoding, Encoding::PublicPem);
        let ec = k.ec_key().unwrap();
        let mut ctx = BigNumContext::new().unwrap();
        let raw = ec
            .public_key()
            .to_bytes(
                ec.group(),
                openssl::ec::PointConversionForm::UNCOMPRESSED,
                &mut ctx,
            )
            .unwrap();
        assert_eq!(
            report(serde_json::json!(STANDARD.encode(&raw[1..])))
                .key
                .public_kind,
            PublicKind::P256XY
        );
    }
    #[test]
    fn exact_wrap_and_type_rejection() {
        for s in [
            "QUJD\n\n",
            "Q UJD\n",
            "QUJD\r\nQUJD\n",
            "QUJD\nQUJD\n",
            "QUJD\r",
        ] {
            assert!(wrapped(s, "\n").is_none());
        }
        for (value, kind) in [
            (serde_json::json!({}), ValueType::Object),
            (serde_json::json!([0]), ValueType::Array),
            (serde_json::json!(null), ValueType::Null),
            (serde_json::json!(1), ValueType::Number),
        ] {
            assert_eq!(report(value).key.value_type, kind);
        }
    }
}
