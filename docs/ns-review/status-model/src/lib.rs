//! Offline device-info model for NS-01. No Bluetooth, network, device reads or CLI.
//! Only public JSON is returned. Generated key is never retained for agreement.
//! A caller must independently verify and authorize a real local address before
//! constructing a live STATUS response; this crate does not provide such a caller.
use openssl::{base64::encode_block, ec::{EcGroup, EcKey}, nid::Nid, pkey::PKey};
use serde_json::{json, Value};

#[derive(Debug, PartialEq, Eq)]
pub enum Blocked { NoAddressConsent, NoVerifiedLocalAddress, InvalidAddress, Crypto }
fn valid_address(address: &str) -> bool {
    let octets: Result<Vec<u8>, _> = address.split(':').map(|x| {
        if x.len() != 2 { return Err(()); }
        u8::from_str_radix(x, 16).map_err(|_| ())
    }).collect();
    matches!(octets, Ok(ref o) if o.len() == 6 && o[0] & 1 == 0 &&
             o.iter().any(|&x| x != 0) && o.as_slice() != [2,0,0,0,0,0])
}
pub fn new_public_status(address_authorized: bool, verified_local_address: Option<&str>) -> Result<Value, Blocked> {
    if !address_authorized { return Err(Blocked::NoAddressConsent); }
    let address = verified_local_address.ok_or(Blocked::NoVerifiedLocalAddress)?;
    if !valid_address(address) { return Err(Blocked::InvalidAddress); }
    let group = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).map_err(|_| Blocked::Crypto)?;
    let ephemeral = EcKey::generate(&group).map_err(|_| Blocked::Crypto)?;
    let ephemeral = PKey::from_ec_key(ephemeral).map_err(|_| Blocked::Crypto)?;
    let spki = ephemeral.public_key_to_der().map_err(|_| Blocked::Crypto)?;
    // Drop private material immediately. This is a compatibility-observation fixture,
    // not a negotiated receiver; no ability to decrypt incoming peer data.
    drop(ephemeral);
    Ok(json!({"state":0, "key":encode_block(&spki), "mac":address.to_ascii_uppercase()}))
}

#[cfg(test)]
mod tests {
    use super::*;
    // This synthetic address is never advertised or used as real identity.
    const FIXTURE: &str = "02:11:22:33:44:55";
    #[test] fn explicit_consent_and_address_required() {
        assert_eq!(new_public_status(false, Some(FIXTURE)), Err(Blocked::NoAddressConsent));
        assert_eq!(new_public_status(true, None), Err(Blocked::NoVerifiedLocalAddress));
    }
    #[test] fn malformed_and_placeholder_denied() {
        for bad in ["", "00:00:00:00:00:00", "02:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "03:11:22:33:44:55", "aa:bb:cc", "a:b:c:d:e:f"] {
            assert_eq!(new_public_status(true, Some(bad)), Err(Blocked::InvalidAddress));
        }
    }
    #[test] fn ephemeral_public_spki_is_real_p256_and_distinct() {
        let first = new_public_status(true, Some(FIXTURE)).unwrap();
        let second = new_public_status(true, Some(FIXTURE)).unwrap();
        assert_ne!(first["key"], second["key"]);
        assert_eq!(first["state"], 0);
        assert_eq!(first["mac"], FIXTURE);
        assert_eq!(first.as_object().unwrap().len(), 3);
        let der = openssl::base64::decode_block(first["key"].as_str().unwrap()).unwrap();
        let public = PKey::public_key_from_der(&der).unwrap();
        assert_eq!(public.ec_key().unwrap().group().curve_name(), Some(Nid::X9_62_PRIME256V1));
    }
}

pub mod request;
pub mod binding;
pub mod transport;
