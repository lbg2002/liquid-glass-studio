//! G8 range diagnostics, exact seven-field G7 schema only.
//! Fixed category reports never contain actual identifiers, MAC, SSID, PSK,
//! frequency, port, JSON values, unknown fields, or decrypted data.
use serde::Deserialize;
use serde_json::value::RawValue;
use zeroize::Zeroizing;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Frame<'a> {
    #[serde(borrow)]
    id: &'a RawValue,
    #[serde(borrow)]
    mac: &'a RawValue,
    #[serde(borrow)]
    port: &'a RawValue,
    #[serde(borrow)]
    freq: &'a RawValue,
    #[serde(borrow)]
    ssid: &'a RawValue,
    #[serde(borrow)]
    psk: &'a RawValue,
    #[serde(borrow)]
    key: &'a RawValue,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Text {
    WrongType,
    Empty,
    Control,
    AboveLegacyLimit,
    TooLong,
    Valid,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Ssid {
    WrongType,
    Empty,
    Control,
    TooLong,
    DirectPrefix,
    QuotedDirectPrefix,
    OtherName,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Psk {
    WrongType,
    TooShort,
    TooLong,
    NonAsciiOrControl,
    Invalid64Hex,
    ValidPassphrase,
    Valid64Hex,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MacFormat {
    WrongType,
    Colon,
    Compact,
    Hyphen,
    Unrecognized,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MacValidity {
    NotParsed,
    Zero,
    Placeholder,
    MulticastOrBroadcast,
    Unicast,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Frequency {
    WrongTypeOrOutOfRange,
    Zero,
    PossibleBandSelector,
    PossibleChannelNumber,
    Primary2Ghz,
    Primary5Ghz,
    Primary6Ghz,
    OtherWifiMhz,
    PossibleKhz,
    OtherNumber,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Port {
    WrongTypeOrOutOfRange,
    Zero,
    Valid,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Key {
    WrongType,
    Empty,
    Nonempty,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Report {
    pub key: Key,
    pub id: Text,
    pub ssid: Ssid,
    pub psk: Psk,
    pub mac_format: MacFormat,
    pub mac_validity: MacValidity,
    pub port: Port,
    pub frequency: Frequency,
}
fn text(v: &RawValue) -> Option<Zeroizing<String>> {
    serde_json::from_str::<String>(v.get())
        .ok()
        .map(Zeroizing::new)
}
fn has_control(v: &str) -> bool {
    v.chars()
        .any(|c| c.is_control() || matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'))
}
fn direct(v: &str) -> bool {
    let b = v.as_bytes();
    b.len() >= 9
        && b.starts_with(b"DIRECT-")
        && b[7].is_ascii_alphanumeric()
        && b[8].is_ascii_alphanumeric()
}
fn id(v: &RawValue) -> Text {
    let Some(v) = text(v) else {
        return Text::WrongType;
    };
    if v.is_empty() {
        Text::Empty
    } else if v.len() > 256 {
        Text::TooLong
    } else if has_control(&v) {
        Text::Control
    } else if v.len() > 128 {
        Text::AboveLegacyLimit
    } else {
        Text::Valid
    }
}
fn ssid(v: &RawValue) -> Ssid {
    let Some(v) = text(v) else {
        return Ssid::WrongType;
    };
    if v.is_empty() || v.trim().is_empty() {
        return Ssid::Empty;
    }
    if has_control(&v) {
        return Ssid::Control;
    }
    if v.len() > 32 {
        return Ssid::TooLong;
    }
    if direct(&v) {
        return Ssid::DirectPrefix;
    }
    if v.strip_prefix('"')
        .and_then(|s| s.strip_suffix('"'))
        .is_some_and(direct)
    {
        return Ssid::QuotedDirectPrefix;
    }
    Ssid::OtherName
}
fn psk(v: &RawValue) -> Psk {
    let Some(v) = text(v) else {
        return Psk::WrongType;
    };
    if v.len() < 8 {
        return Psk::TooShort;
    }
    if v.len() > 64 {
        return Psk::TooLong;
    }
    if !v.bytes().all(|b| (0x20..=0x7e).contains(&b)) {
        return Psk::NonAsciiOrControl;
    }
    if v.len() == 64 {
        if v.bytes().all(|b| b.is_ascii_hexdigit()) {
            Psk::Valid64Hex
        } else {
            Psk::Invalid64Hex
        }
    } else {
        Psk::ValidPassphrase
    }
}
/// Equivalent EUI48 text only. No partial prefix, guessed role, plus sign,
/// mixed delimiter, odd-length or wildcard. No input/output logging.
fn mac_parse(v: &str) -> (MacFormat, Option<Zeroizing<[u8; 6]>>) {
    use MacFormat::*;
    let mut hex = Zeroizing::new([0u8; 12]);
    let b = v.as_bytes();
    let format = if b.len() == 12 && b.iter().all(|b| b.is_ascii_hexdigit()) {
        hex.copy_from_slice(b);
        Compact
    } else if b.len() == 17 && (b[2] == b':' || b[2] == b'-') {
        let delimiter = b[2];
        let mut j = 0;
        for (i, c) in b.iter().copied().enumerate() {
            if (i + 1) % 3 == 0 {
                if c != delimiter {
                    return (Unrecognized, None);
                }
            } else {
                if !c.is_ascii_hexdigit() {
                    return (Unrecognized, None);
                }
                hex[j] = c;
                j += 1;
            }
        }
        if delimiter == b':' { Colon } else { Hyphen }
    } else {
        return (Unrecognized, None);
    };
    let mut bytes = Zeroizing::new([0u8; 6]);
    for (i, p) in hex.chunks_exact(2).enumerate() {
        let digit = |c| match c {
            b'0'..=b'9' => c - b'0',
            b'a'..=b'f' => c - b'a' + 10,
            b'A'..=b'F' => c - b'A' + 10,
            _ => 0,
        };
        bytes[i] = digit(p[0]) * 16 + digit(p[1]);
    }
    (format, Some(bytes))
}
fn mac_validity(b: &[u8; 6]) -> MacValidity {
    if *b == [0; 6] {
        MacValidity::Zero
    } else if *b == [2, 0, 0, 0, 0, 0] {
        MacValidity::Placeholder
    } else if b[0] & 1 != 0 {
        MacValidity::MulticastOrBroadcast
    } else {
        MacValidity::Unicast
    }
}
fn mac(v: &RawValue) -> (MacFormat, MacValidity) {
    let Some(v) = text(v) else {
        return (MacFormat::WrongType, MacValidity::NotParsed);
    };
    let (f, b) = mac_parse(&v);
    let result = b
        .as_ref()
        .map_or(MacValidity::NotParsed, |b| mac_validity(b));
    (f, result)
}
/// For separately authorized parser use, lossless MAC text normalization only.
/// Does not establish Bluetooth vs P2P group interface/BSSID role or approval.
pub fn normalize_unicast_mac(v: &str) -> Option<Zeroizing<String>> {
    let (_, b) = mac_parse(v);
    let b = b?;
    if mac_validity(&b) != MacValidity::Unicast {
        return None;
    }
    // Format only into the zeroizing return string, no extra scalar strings.
    let mut out = Zeroizing::new(String::with_capacity(17));
    use std::fmt::Write;
    for (i, val) in b.iter().enumerate() {
        if i != 0 {
            out.push(':');
        }
        write!(&mut *out, "{val:02x}").ok()?;
    }
    Some(out)
}
fn frequency(v: &RawValue) -> Frequency {
    use Frequency::*;
    let Ok(f) = serde_json::from_str::<u32>(v.get()) else {
        return WrongTypeOrOutOfRange;
    };
    if f == 0 {
        return Zero;
    }
    if (1..=3).contains(&f) {
        return PossibleBandSelector;
    }
    if (4..=233).contains(&f) {
        return PossibleChannelNumber;
    }
    if f == 2484 || (2412..=2472).contains(&f) && (f - 2412) % 5 == 0 {
        return Primary2Ghz;
    }
    if (5180..=5320).contains(&f) && (f - 5180) % 20 == 0
        || (5500..=5720).contains(&f) && (f - 5500) % 20 == 0
        || (5745..=5885).contains(&f) && (f - 5745) % 20 == 0
    {
        return Primary5Ghz;
    }
    if f == 5935 || (5955..=7115).contains(&f) && (f - 5955) % 20 == 0 {
        return Primary6Ghz;
    }
    if (2300..=7125).contains(&f) {
        return OtherWifiMhz;
    }
    if (2300000..=7125000).contains(&f) && f % 1000 == 0 {
        return PossibleKhz;
    }
    OtherNumber
}
fn port(v: &RawValue) -> Port {
    match serde_json::from_str::<u16>(v.get()) {
        Ok(0) => Port::Zero,
        Ok(_) => Port::Valid,
        Err(_) => Port::WrongTypeOrOutOfRange,
    }
}
fn key(v: &RawValue) -> Key {
    match text(v) {
        None => Key::WrongType,
        Some(s) if s.is_empty() => Key::Empty,
        Some(_) => Key::Nonempty,
    }
}
/// Exact schema and raw size bounded. Input is borrowed from a zeroizing
/// caller; all textual deserialized fields are zeroized on scope exit.
pub fn inspect(input: &[u8]) -> Option<Report> {
    if input.is_empty() || input.len() > 4096 {
        return None;
    }
    let e: Frame<'_> = serde_json::from_slice(input).ok()?;
    let (mf, mv) = mac(e.mac);
    Some(Report {
        key: key(e.key),
        id: id(e.id),
        ssid: ssid(e.ssid),
        psk: psk(e.psk),
        mac_format: mf,
        mac_validity: mv,
        port: port(e.port),
        frequency: frequency(e.freq),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{Value, json};
    fn fixture() -> Value {
        json!({"id":"synthetic-id","mac":"02:13:24:35:46:57","port":43210,"freq":5180,"ssid":"DIRECT-xyfixture","psk":"AbCd1234","key":""})
    }
    fn r(v: Value) -> Report {
        inspect(v.to_string().as_bytes()).unwrap()
    }
    #[test]
    fn diagnostic_reports_every_field_without_values() {
        let r = r(fixture());
        assert_eq!(r.key, Key::Empty);
        assert_eq!(r.id, Text::Valid);
        assert_eq!(r.ssid, Ssid::DirectPrefix);
        assert_eq!(r.psk, Psk::ValidPassphrase);
        assert_eq!(r.mac_format, MacFormat::Colon);
        assert_eq!(r.mac_validity, MacValidity::Unicast);
        assert_eq!(r.port, Port::Valid);
        assert_eq!(r.frequency, Frequency::Primary5Ghz);
        let out = format!("{r:?}");
        for forbidden in [
            "synthetic-id",
            "02:13:24:35:46:57",
            "DIRECT-xyfixture",
            "AbCd1234",
            "43210",
            "5180",
        ] {
            assert!(!out.contains(forbidden));
        }
    }
    #[test]
    fn lossless_mac_delimiters_and_invalid_values() {
        for (s, f) in [
            ("02:13:24:35:46:57", MacFormat::Colon),
            ("021324354657", MacFormat::Compact),
            ("02-13-24-35-46-57", MacFormat::Hyphen),
        ] {
            let mut v = fixture();
            v["mac"] = json!(s);
            let p = r(v);
            assert_eq!(p.mac_format, f);
            assert_eq!(p.mac_validity, MacValidity::Unicast);
            assert_eq!(
                normalize_unicast_mac(s).unwrap().as_str(),
                "02:13:24:35:46:57"
            );
        }
        for s in [
            "+2:13:24:35:46:57",
            "02:13-24:35:46:57",
            "02:13:24:35:46:57 ",
            "00:00:00:00:00:00",
            "02:00:00:00:00:00",
            "01:13:24:35:46:57",
            "FF-FF-FF-FF-FF-FF",
        ] {
            assert!(normalize_unicast_mac(s).is_none());
        }
    }
    #[test]
    fn frequency_and_other_field_categories() {
        for (f, c) in [
            (0, Frequency::Zero),
            (2, Frequency::PossibleBandSelector),
            (36, Frequency::PossibleChannelNumber),
            (2437, Frequency::Primary2Ghz),
            (5745, Frequency::Primary5Ghz),
            (5955, Frequency::Primary6Ghz),
            (5210, Frequency::OtherWifiMhz),
            (5180000, Frequency::PossibleKhz),
            (999999, Frequency::OtherNumber),
        ] {
            let mut v = fixture();
            v["freq"] = json!(f);
            assert_eq!(r(v).frequency, c);
        }
        let mut v = fixture();
        v["id"] = json!("");
        v["ssid"] = json!("\"DIRECT-xyfixture\"");
        v["psk"] = json!("short");
        v["port"] = json!(0);
        v["key"] = json!("nonempty");
        let p = r(v);
        assert_eq!(p.id, Text::Empty);
        assert_eq!(p.ssid, Ssid::QuotedDirectPrefix);
        assert_eq!(p.psk, Psk::TooShort);
        assert_eq!(p.port, Port::Zero);
        assert_eq!(p.key, Key::Nonempty);
    }
    #[test]
    fn strict_schema_rejects_unknown_duplicates() {
        let mut v = fixture();
        v["unknown"] = json!("hidden");
        assert!(inspect(v.to_string().as_bytes()).is_none());
        let s = fixture().to_string().replacen('{', "{\"id\":null,", 1);
        assert!(inspect(s.as_bytes()).is_none());
    }
}
