//! Offline shape classifier. Never decrypts, never emits values, never authorizes a request.
use openssl::{base64::{decode_block, encode_block}, nid::Nid, pkey::PKey};
use serde::Deserialize;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct PublicShape<'a> {
    id: &'a str,
    ssid: &'a str,
    psk: &'a str,
    mac: &'a str,
    port: u16,
    key: &'a str,
    #[serde(rename="catShare", default)]
    cat_share: Option<i32>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Shape { Rejected, UnauthenticatedEncoding }

fn encoded(s: &str, max: usize) -> Option<Vec<u8>> {
    if s.is_empty() || s.len() > max || !s.is_ascii() { return None; }
    let bytes = decode_block(s).ok()?;
    if bytes.is_empty() || encode_block(&bytes) != s { return None; }
    Some(bytes)
}

/// Validate canonical RFC4648 Base64 shape without decoding ciphertext bytes.
fn ciphertext_shape(s: &str, max: usize) -> bool {
    let b = s.as_bytes();
    if b.is_empty() || b.len() > max || b.len() % 4 != 0 { return false; }
    let padding = b.iter().rev().take_while(|&&v|v==b'=').count();
    if padding > 2 { return false; }
    fn sextet(v:u8)->Option<u8> { match v {
        b'A'..=b'Z'=>Some(v-b'A'), b'a'..=b'z'=>Some(v-b'a'+26),
        b'0'..=b'9'=>Some(v-b'0'+52), b'+'=>Some(62), b'/'=>Some(63), _=>None
    }}
    let end=b.len()-padding;
    if end==0 || !b[..end].iter().all(|v|sextet(*v).is_some()) { return false; }
    let last=sextet(b[end-1]).unwrap();
    match padding { 0=>true, 1=>last&3==0, 2=>last&15==0, _=>false }
}
pub fn classify(input: &[u8]) -> Shape {
    if input.len() > 4096 { return Shape::Rejected; }
    let Ok(s) = serde_json::from_slice::<PublicShape<'_>>(input) else { return Shape::Rejected; };
    if s.id.is_empty() || s.id.len() > 64 ||
        !s.id.bytes().all(|x| x.is_ascii_alphanumeric() || b"-_".contains(&x)) ||
        s.port == 0 || s.cat_share.is_some_and(|v| v < 0) {
        return Shape::Rejected;
    }
    if !ciphertext_shape(s.ssid, 128) || !ciphertext_shape(s.psk, 128) || !ciphertext_shape(s.mac, 64) {
        return Shape::Rejected;
    }
    let Some(der) = encoded(s.key, 256) else { return Shape::Rejected; };
    let Ok(key) = PKey::public_key_from_der(&der) else { return Shape::Rejected; };
    let Ok(ec) = key.ec_key() else { return Shape::Rejected; };
    if ec.group().curve_name() != Some(Nid::X9_62_PRIME256V1) || ec.check_key().is_err() ||
        key.public_key_to_der().ok().as_deref() != Some(der.as_slice()) {
        return Shape::Rejected;
    }
    // Base64 and an EC public key are not proof of encryption, integrity or authentication.
    Shape::UnauthenticatedEncoding
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::new_public_status;
    fn sample() -> serde_json::Value {
        let key = new_public_status(true, Some("02:11:22:33:44:55")).unwrap()["key"].clone();
        serde_json::json!({"id":"test-id","ssid":"YWJj","psk":"ZGVm","mac":"Z2hp","port":1234,"key":key})
    }
    fn run(v: &serde_json::Value) -> Shape { classify(&serde_json::to_vec(v).unwrap()) }
    #[test] fn plausible_shape_is_never_authenticated() {
        assert_eq!(run(&sample()), Shape::UnauthenticatedEncoding);
    }
    #[test] fn absent_key_plaintext_or_size_are_rejected() {
        let mut s=sample(); s.as_object_mut().unwrap().remove("key");
        assert_eq!(run(&s), Shape::Rejected);
        let mut s=sample(); s["psk"]="not valid base64".into();
        assert_eq!(run(&s), Shape::Rejected);
        assert_eq!(classify(&[b' ';4097]), Shape::Rejected);
    }
    #[test] fn rejects_unknown_duplicate_or_wrong_type() {
        let mut s=sample(); s["newField"]=1.into();
        assert_eq!(run(&s), Shape::Rejected);
        let s = serde_json::to_string(&sample()).unwrap();
        assert_eq!(classify(format!("{{\"id\":\"duplicate\",{}", &s[1..]).as_bytes()), Shape::Rejected);
        let mut s=sample(); s["port"]=0.into(); assert_eq!(run(&s),Shape::Rejected);
        let mut s=sample(); s["key"]="YWJj".into(); assert_eq!(run(&s),Shape::Rejected);
    }
}
