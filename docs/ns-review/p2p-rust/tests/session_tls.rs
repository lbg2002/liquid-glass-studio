use ns01_offline_p2p::session_tls::{self, Error, SessionPin};
use openssl::{
    asn1::Asn1Time,
    hash::MessageDigest,
    pkey::{PKey, Private},
    rsa::Rsa,
    sha::sha256,
    ssl::{SslAcceptor, SslMethod},
    x509::{X509, X509NameBuilder},
};
use std::{
    io::{Read, Write},
    os::unix::net::UnixStream,
    thread,
    time::Duration,
};
fn cert() -> (X509, PKey<Private>) {
    let k = PKey::from_rsa(Rsa::generate(2048).unwrap()).unwrap();
    let mut name = X509NameBuilder::new().unwrap();
    name.append_entry_by_text("CN", "fixture-only").unwrap();
    let name = name.build();
    let mut b = X509::builder().unwrap();
    b.set_version(2).unwrap();
    b.set_subject_name(&name).unwrap();
    b.set_issuer_name(&name).unwrap();
    b.set_pubkey(&k).unwrap();
    b.set_not_before(&Asn1Time::days_from_now(0).unwrap())
        .unwrap();
    b.set_not_after(&Asn1Time::days_from_now(1).unwrap())
        .unwrap();
    b.sign(&k, MessageDigest::sha256()).unwrap();
    (b.build(), k)
}
fn pair(c: &X509, k: &PKey<Private>, expect_app: bool) -> (UnixStream, thread::JoinHandle<()>) {
    let (cl, srv) = UnixStream::pair().unwrap();
    for s in [&cl, &srv] {
        s.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
        s.set_write_timeout(Some(Duration::from_secs(3))).unwrap();
    }
    let mut a = SslAcceptor::mozilla_intermediate_v5(SslMethod::tls_server()).unwrap();
    a.set_certificate(c).unwrap();
    a.set_private_key(k).unwrap();
    let a = a.build();
    let j = thread::spawn(move || match a.accept(srv) {
        Ok(mut s) if expect_app => {
            let mut b = [0; 4];
            s.read_exact(&mut b).unwrap();
            assert_eq!(&b, b"ping");
            s.write_all(b"pong").unwrap();
        }
        Ok(_) => panic!("unexpected successful TLS handshake"),
        Err(_) if !expect_app => (),
        Err(_) => panic!("expected TLS handshake"),
    });
    (cl, j)
}
#[test]
fn rejected_first_handshake_then_explicit_once_confirmed_pinned_tls() {
    let (c, k) = cert();
    let (cl, j) = pair(&c, &k, false);
    let leaf = session_tls::observe_reject(cl).unwrap();
    j.join().unwrap();
    assert_eq!(leaf.fingerprint(), sha256(&c.to_der().unwrap()));
    let f = leaf.fingerprint();
    let pin = leaf.confirm(true, f).unwrap();
    for _ in 0..2 {
        let (cl, j) = pair(&c, &k, true);
        let mut stream = pin.connect(cl).unwrap();
        stream.write_all(b"ping").unwrap();
        let mut b = [0; 4];
        stream.read_exact(&mut b).unwrap();
        assert_eq!(&b, b"pong");
        j.join().unwrap();
    }
}
#[test]
fn pin_rejects_replaced_leaf_and_nonapproval() {
    let (c, k) = cert();
    let der = c.to_der().unwrap();
    let digest = sha256(&der);
    assert!(matches!(
        SessionPin::from_confirmed_certificate(der.clone(), digest, false),
        Err(Error::NotConfirmed)
    ));
    assert!(matches!(
        SessionPin::from_confirmed_certificate(der.clone(), [0; 32], true),
        Err(Error::Invalid)
    ));
    let pin = SessionPin::from_confirmed_certificate(der, digest, true).unwrap();
    let (other, other_key) = cert();
    let (cl, j) = pair(&other, &other_key, false);
    assert!(matches!(pin.connect(cl), Err(Error::Tls)));
    j.join().unwrap();
    let (cl, j) = pair(&c, &k, false);
    let leaf = session_tls::observe_reject(cl).unwrap();
    j.join().unwrap();
    assert!(matches!(
        leaf.confirm(false, digest),
        Err(Error::NotConfirmed)
    ));
}
