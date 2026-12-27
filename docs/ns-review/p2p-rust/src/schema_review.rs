//! One-shot local owner review of top-level JSON schema names and lexical types.
//! Default disabled; no raw values, nested keys, payload, credentials, storage
//! or network. Even short identifiers can be personal, so keep output local
//! and do not automatically transmit or log it. Never a decoder/acceptance rule.
use serde::{
    Deserialize,
    de::{self, MapAccess, Visitor},
};
use serde_json::value::RawValue;
use std::io::Write;
use zeroize::Zeroizing;
const MAX_KEYS: usize = 16;
const KNOWN: &[&str] = &["id", "ssid", "psk", "mac", "port", "key", "catShare"];
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum ValueType {
    String,
    Number,
    Boolean,
    Object,
    Array,
    Null,
}
fn value_type(v: &RawValue) -> Option<ValueType> {
    Some(match v.get().as_bytes().first()? {
        b'"' => ValueType::String,
        b'{' => ValueType::Object,
        b'[' => ValueType::Array,
        b'n' => ValueType::Null,
        b't' | b'f' => ValueType::Boolean,
        b'-' | b'0'..=b'9' => ValueType::Number,
        _ => return None,
    })
}
fn safe_identifier(name: &str) -> bool {
    if KNOWN.contains(&name) {
        return true;
    }
    let b = name.as_bytes();
    if !(1..=24).contains(&b.len())
        || !b[0].is_ascii_alphabetic()
        || !b.iter().all(|x| x.is_ascii_alphanumeric() || *x == b'_')
    {
        return false;
    }
    // Account/address/token-like forms: no punctuation except underscore,
    // no long digit runs, no long all-hex or high-mix strings.
    let digits = b.iter().filter(|x| x.is_ascii_digit()).count();
    if digits > 2
        || b.windows(2)
            .any(|x| x[0].is_ascii_digit() && x[1].is_ascii_digit())
        || (b.len() >= 8 && b.iter().all(u8::is_ascii_hexdigit))
    {
        return false;
    }
    let upper = b.iter().filter(|x| x.is_ascii_uppercase()).count();
    let lower = b.iter().filter(|x| x.is_ascii_lowercase()).count();
    if b.len() > 12 && digits > 0 && upper > 2 && lower > 2 {
        return false;
    }
    if b.len() > 16
        && b.windows(2)
            .filter(|x| x[0].is_ascii_lowercase() && x[1].is_ascii_uppercase())
            .count()
            > 3
    {
        return false;
    }
    true
}
struct LocalEntry {
    name: Option<Zeroizing<String>>,
    kind: ValueType,
}
struct LocalSchema {
    entries: Vec<LocalEntry>,
    duplicates: bool,
}
impl<'de> Deserialize<'de> for LocalSchema {
    fn deserialize<D: de::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> Visitor<'de> for V {
            type Value = LocalSchema;
            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("bounded top-level object")
            }
            fn visit_map<M: MapAccess<'de>>(self, mut m: M) -> Result<LocalSchema, M::Error> {
                let mut entries = Vec::new();
                let mut names: Vec<Zeroizing<String>> = Vec::new();
                let mut duplicates = false;
                while let Some(raw_name) = m.next_key::<String>()? {
                    let name = Zeroizing::new(raw_name);
                    if entries.len() == MAX_KEYS {
                        return Err(de::Error::custom("schema count limit"));
                    }
                    // Borrow a complete lexical value; never decode its
                    // content, including any nested keys or strings.
                    let v = m.next_value::<&RawValue>()?;
                    let kind = value_type(v).ok_or_else(|| de::Error::custom("invalid type"))?;
                    duplicates |= names.iter().any(|x| x.as_str() == name.as_str());
                    let shown = safe_identifier(&name).then(|| Zeroizing::new(name.to_string()));
                    names.push(name);
                    entries.push(LocalEntry { name: shown, kind });
                }
                Ok(LocalSchema {
                    entries,
                    duplicates,
                })
            }
        }
        d.deserialize_map(V)
    }
}
/// Only caller's explicit local approval enables this report. The writer must
/// be the same local terminal's private pipe; caller must never upload it.
pub fn write_local_review(
    input: &[u8],
    local_approval: bool,
    mut w: impl Write,
) -> std::io::Result<bool> {
    if !local_approval || input.is_empty() || input.len() > 4096 {
        return Ok(false);
    }
    let Ok(schema) = serde_json::from_slice::<LocalSchema>(input) else {
        writeln!(w, "LOCAL_SCHEMA_UNAVAILABLE")?;
        return Ok(false);
    };
    writeln!(w, "LOCAL_SCHEMA_BEGIN duplicates={}", schema.duplicates)?;
    for e in schema.entries {
        // Explicit redaction never includes a hash, length or fragments.
        writeln!(
            w,
            "LOCAL_SCHEMA_FIELD {} {:?}",
            e.name.as_ref().map(|x| x.as_str()).unwrap_or("[redacted]"),
            e.kind
        )?;
    }
    writeln!(w, "LOCAL_SCHEMA_END")?;
    Ok(true)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn local_opt_in_only_and_no_payload_or_nested_names() {
        let fixture=br#"{"key":"DO_NOT_ECHO","version":1,"user9999":"DO_NOT_ECHO","alice@example.com":"PRIVATE","nest":{"nestedSecret":"PRIVATE"},"arr":[{"nestedSecret":"PRIVATE"}],"bad\u001b":"PRIVATE","catShare":null}"#;
        let mut out = Vec::new();
        assert!(!write_local_review(fixture, false, &mut out).unwrap());
        assert!(out.is_empty());
        assert!(write_local_review(fixture, true, &mut out).unwrap());
        let s = String::from_utf8(out).unwrap();
        assert!(
            s.contains("LOCAL_SCHEMA_FIELD key String")
                && s.contains("LOCAL_SCHEMA_FIELD version Number")
        );
        assert!(
            s.contains("LOCAL_SCHEMA_FIELD nest Object")
                && s.contains("LOCAL_SCHEMA_FIELD arr Array")
        );
        assert!(s.contains("LOCAL_SCHEMA_FIELD catShare Null") && s.contains("[redacted]"));
        for private in [
            "DO_NOT_ECHO",
            "PRIVATE",
            "nestedSecret",
            "alice",
            "user9999",
            "\u{1b}",
        ] {
            assert!(!s.contains(private))
        }
    }
    #[test]
    fn excess_count_and_invalid_input_have_no_names() {
        let v = (0..17)
            .map(|i| format!(r#""f{i}":null"#))
            .collect::<Vec<_>>()
            .join(",");
        let s = format!("{{{v}}}");
        let mut out = Vec::new();
        assert!(!write_local_review(s.as_bytes(), true, &mut out).unwrap());
        assert_eq!(out, b"LOCAL_SCHEMA_UNAVAILABLE\n");
        assert!(!safe_identifier("0123456789ABCDEF"));
        assert!(!safe_identifier("123"));
        assert!(!safe_identifier("a1b2C3d4TOKEN"));
        assert!(!safe_identifier("a.b"));
    }
}
