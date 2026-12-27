//! Synthetic design contract, not MTA protocol, no network or certificate bypass.
//! Trusted identity originates outside this model; do not derive from peer name/MAC/IP.
use openssl::{hash::MessageDigest, pkey::{PKeyRef,Public}, sign::Verifier};
#[derive(Clone, Copy)]
pub struct Offer {
    pub nonce: [u8;32],
    pub peer_ephemeral_spki_sha256: [u8;32],
    pub local_ephemeral_spki_sha256: [u8;32],
    pub tls_cert_sha256: [u8;32],
    pub file_manifest_sha256: [u8;32],
}
fn transcript(o:&Offer)->Vec<u8> {
    let mut v = b"LiquidSend NS-01 synthetic authenticated offer v1\0".to_vec();
    for f in [o.nonce,o.peer_ephemeral_spki_sha256,o.local_ephemeral_spki_sha256,o.tls_cert_sha256,o.file_manifest_sha256] {
        v.extend_from_slice(&f);
    }
    v
}
pub struct Challenge { nonce:[u8;32], expires:u64, used:bool }
impl Challenge {
    pub fn new(nonce:[u8;32],expires:u64)->Self { Self{nonce,expires,used:false} }
    pub fn verify_once(&mut self, now:u64, o:&Offer, authenticated_key:Option<&PKeyRef<Public>>,
        sig:&[u8], expected_local_ephemeral:[u8;32], independently_verified_tls:[u8;32],
        user_authorized_exact_offer:bool)->bool {
        if self.used { return false; }
        self.used=true; // fail-closed: even malformed or rejected consumes this challenge
        if now>=self.expires || !user_authorized_exact_offer || o.nonce!=self.nonce ||
            o.local_ephemeral_spki_sha256!=expected_local_ephemeral ||
            o.tls_cert_sha256!=independently_verified_tls || sig.len()>128 { return false; }
        let Some(k)=authenticated_key else { return false; };
        let Ok(mut verifier)=Verifier::new(MessageDigest::sha256(),k) else { return false; };
        verifier.update(&transcript(o)).is_ok() && verifier.verify(sig).unwrap_or(false)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    use openssl::{ec::{EcGroup,EcKey},nid::Nid,pkey::PKey,sign::Signer,derive::Deriver,sha::sha256};
    fn key()->PKey<openssl::pkey::Private> {
        PKey::from_ec_key(EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap()).unwrap()
    }
    fn sample()->(Offer,PKey<Public>,Vec<u8>) {
        let a=key(); let b=key(); let identity=key();
        // Synthetic ephemeral agreement only. Nothing persisted or logged.
        let mut da=Deriver::new(&a).unwrap(); da.set_peer(&b).unwrap();
        let mut db=Deriver::new(&b).unwrap(); db.set_peer(&a).unwrap();
        let sa=da.derive_to_vec().unwrap(); let sb=db.derive_to_vec().unwrap();
        assert!(openssl::memcmp::eq(&sa,&sb));
        let offer=Offer{nonce:[1;32],peer_ephemeral_spki_sha256:sha256(&a.public_key_to_der().unwrap()),
            local_ephemeral_spki_sha256:sha256(&b.public_key_to_der().unwrap()),tls_cert_sha256:[3;32],file_manifest_sha256:[4;32]};
        let mut signer=Signer::new(MessageDigest::sha256(),&identity).unwrap();
        signer.update(&transcript(&offer)).unwrap();
        let sig=signer.sign_to_vec().unwrap();
        (offer,PKey::public_key_from_der(&identity.public_key_to_der().unwrap()).unwrap(),sig)
    }
    #[test] fn one_time_verified_binding_and_replay() {
        let (o,key,sig)=sample(); let mut c=Challenge::new(o.nonce,10);
        assert!(c.verify_once(1,&o,Some(&key),&sig,o.local_ephemeral_spki_sha256,o.tls_cert_sha256,true));
        assert!(!c.verify_once(2,&o,Some(&key),&sig,o.local_ephemeral_spki_sha256,o.tls_cert_sha256,true));
    }
    #[test] fn no_identity_no_approval_expiry_or_tls_mismatch() {
        let (o,key,sig)=sample();
        for (t,identity,tls,allow) in [(1,None,o.tls_cert_sha256,true),(10,Some(&*key),o.tls_cert_sha256,true),
            (1,Some(&*key),[0;32],true),(1,Some(&*key),o.tls_cert_sha256,false)] {
            assert!(!Challenge::new(o.nonce,10).verify_once(t,&o,identity,&sig,o.local_ephemeral_spki_sha256,tls,allow));
        }
    }
    #[test] fn changed_manifest_signature_or_challenge_fails() {
        let (mut o,key,sig)=sample(); o.file_manifest_sha256=[9;32];
        assert!(!Challenge::new(o.nonce,10).verify_once(1,&o,Some(&key),&sig,o.local_ephemeral_spki_sha256,o.tls_cert_sha256,true));
        let (o,key,mut sig)=sample(); sig[0]^=1;
        assert!(!Challenge::new(o.nonce,10).verify_once(1,&o,Some(&key),&sig,o.local_ephemeral_spki_sha256,o.tls_cert_sha256,true));
        assert!(!Challenge::new([9;32],10).verify_once(1,&o,Some(&key),&sig,o.local_ephemeral_spki_sha256,o.tls_cert_sha256,true));
    }
}
