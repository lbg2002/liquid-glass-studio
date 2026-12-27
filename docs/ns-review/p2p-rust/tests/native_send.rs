mod support;
use ns01_offline_p2p::{
    native_receive,
    native_send::{Error, Outcome, PreparedFile, Session},
    receive_fixture::{Commit, Entry, PrivateRoot},
    session_tls::SessionPin,
};
use openssl::{
    asn1::Asn1Time,
    hash::MessageDigest,
    pkey::{PKey, Private},
    rsa::Rsa,
    sha::sha256,
    x509::{X509, X509NameBuilder},
};
use std::{
    fs::{self, File},
    io::{Read, Seek, SeekFrom, Write},
    net::SocketAddrV4,
    os::unix::fs::PermissionsExt,
    sync::atomic::AtomicBool,
    thread,
    time::Duration,
};
use tungstenite::Message;
const BODY: &[u8] = b"locally approved synthetic transfer content";
fn cert() -> (X509, PKey<Private>) {
    let k = PKey::from_rsa(Rsa::generate(2048).unwrap()).unwrap();
    let mut n = X509NameBuilder::new().unwrap();
    n.append_entry_by_text("CN", "fixture").unwrap();
    let n = n.build();
    let mut b = X509::builder().unwrap();
    b.set_version(2).unwrap();
    b.set_subject_name(&n).unwrap();
    b.set_issuer_name(&n).unwrap();
    b.set_pubkey(&k).unwrap();
    b.set_not_before(&Asn1Time::days_from_now(0).unwrap())
        .unwrap();
    b.set_not_after(&Asn1Time::days_from_now(1).unwrap())
        .unwrap();
    b.sign(&k, MessageDigest::sha256()).unwrap();
    (b.build(), k)
}
fn pair() -> (support::Stream, support::Stream) {
    support::pair(Duration::from_secs(4))
}
fn entry() -> Entry {
    Entry {
        name: "fixture.bin".into(),
        size: BODY.len() as u64,
        sha256: sha256(BODY),
    }
}
fn input() -> File {
    let mut f = tempfile::tempfile().unwrap();
    f.write_all(BODY).unwrap();
    f.seek(SeekFrom::Start(0)).unwrap();
    f
}
fn prepared() -> PreparedFile {
    PreparedFile::from_selected(input(), entry(), "application/octet-stream", true).unwrap()
}
fn session() -> (Session, SessionPin, SocketAddrV4) {
    let (c, k) = cert();
    let der = c.to_der().unwrap();
    let fp = sha256(&der);
    let endpoint = "127.0.0.1:32145".parse().unwrap();
    (
        Session::new(c, k, fp, endpoint, true).unwrap(),
        SessionPin::from_confirmed_certificate(der, fp, true).unwrap(),
        endpoint,
    )
}
#[test]
fn genuine_tls_ws_https_sender_to_existing_receiver_and_digest() {
    round_trip(BODY, "fixture.bin", "application/octet-stream");
}

#[test]
fn multiple_tls_records_and_partial_last_chunk() {
    let body: Vec<u8> = (0..(16 * 65536 + 37)).map(|i| (i % 251) as u8).collect();
    round_trip(&body, "fixture.bin", "application/octet-stream");
}

#[test]
#[cfg(feature = "memory-loopback")]
#[ignore = "requires the local, digest-pinned G6 synthetic fixture"]
fn g6_phone_fixture_round_trip() {
    let path = std::env::var_os("NS01_G6_FIXTURE").expect("set NS01_G6_FIXTURE");
    let mut body = Vec::new();
    File::open(path)
        .unwrap()
        .take(276)
        .read_to_end(&mut body)
        .unwrap();
    assert_eq!(body.len(), 275);
    let digest: String = sha256(&body).iter().map(|v| format!("{v:02x}")).collect();
    assert_eq!(
        digest,
        "10536d3a049f02a279d53af3f5732838012dc1bc01d8a9cbedde329da2747d4c"
    );
    round_trip(&body, "NS01-test-G6.png", "image/png");
}

fn round_trip(body: &[u8], name: &str, mime: &str) {
    let (s, p, e) = session();
    let expected = Entry {
        name: name.into(),
        size: body.len() as u64,
        sha256: sha256(body),
    };
    let mut input = tempfile::tempfile().unwrap();
    input.write_all(body).unwrap();
    let file = PreparedFile::from_selected(input, expected.clone(), mime, true).unwrap();
    let (wc, ws) = pair();
    let (dc, ds) = pair();
    let root = tempfile::tempdir().unwrap();
    fs::set_permissions(root.path(), fs::Permissions::from_mode(0o700)).unwrap();
    let srv = thread::spawn(move || {
        let cancel = AtomicBool::new(false);
        let pending = s.offer(ws, |_| true, file, "fixture", &cancel).unwrap();
        let download = s.accept_download(ds, |_| true, &cancel).unwrap();
        pending
            .wait_decision(&cancel)
            .unwrap()
            .transfer(download, &cancel)
    });
    let c = AtomicBool::new(false);
    let pending = native_receive::open(&p, e, wc, &c).unwrap();
    assert_eq!(pending.offered_file(), (name, body.len() as u64));
    let outcome = pending
        .receive_expected(
            dc,
            PrivateRoot::from_handle(File::open(root.path()).unwrap()).unwrap(),
            expected,
            true,
            "batch",
            &c,
        )
        .unwrap();
    assert_eq!(outcome.commit, Commit::Published);
    assert!(outcome.sender_notified);
    assert_eq!(
        fs::read(root.path().join("batch").join(name)).unwrap(),
        body
    );
    assert_eq!(srv.join().unwrap(), Ok(Outcome::PeerReportedSuccess));
}
#[test]
fn actual_ws_rejection_no_download_and_reuse_blocked() {
    let (s, p, e) = session();
    let (wc, ws) = pair();
    let server = thread::spawn(move || {
        let c = AtomicBool::new(false);
        let pending = s.offer(ws, |_| true, prepared(), "fixture", &c).unwrap();
        assert!(matches!(pending.wait_decision(&c), Err(Error::Rejected)));
        let (_, x) = pair();
        assert!(matches!(
            s.offer(x, |_| true, prepared(), "fixture", &c),
            Err(Error::Peer)
        ));
    });
    let c = AtomicBool::new(false);
    native_receive::open(&p, e, wc, &c)
        .unwrap()
        .reject()
        .unwrap();
    server.join().unwrap();
}
#[test]
fn local_selection_rejects_invalid_manifest_consent_and_changed_bytes() {
    let mut x = entry();
    x.name = "../fixture.bin".into();
    assert!(matches!(
        PreparedFile::from_selected(input(), x, "application/octet-stream", true),
        Err(Error::File)
    ));
    let mut x = entry();
    x.sha256[0] ^= 1;
    assert!(matches!(
        PreparedFile::from_selected(input(), x, "application/octet-stream", true),
        Err(Error::Integrity)
    ));
    assert!(matches!(
        PreparedFile::from_selected(input(), entry(), "application/octet-stream", false),
        Err(Error::Consent)
    ));
    assert!(matches!(
        PreparedFile::from_selected(input(), entry(), "bad\r\nHeader: injection", true),
        Err(Error::File)
    ));
}
#[test]
fn preauthorization_cancel_and_wrong_cert_are_fail_closed() {
    let (s, p, _) = session();
    let (_, ws) = pair();
    assert!(matches!(
        s.offer(
            ws,
            |_| false,
            prepared(),
            "fixture",
            &AtomicBool::new(false)
        ),
        Err(Error::Peer)
    ));
    let (s, _, e) = session();
    let (_, ws) = pair();
    assert!(matches!(
        s.offer(ws, |_| true, prepared(), "fixture", &AtomicBool::new(true)),
        Err(Error::Cancelled)
    ));
    let (c, k) = cert();
    assert!(matches!(
        Session::new(c, k, [0; 32], e, true),
        Err(Error::Tls)
    ));
    let (s, _, e) = session();
    let (wc, ws) = pair();
    let j = thread::spawn(move || {
        s.offer(ws, |_| true, prepared(), "fixture", &AtomicBool::new(false))
            .err()
            .unwrap()
    });
    assert!(native_receive::open(&p, e, wc, &AtomicBool::new(false)).is_err());
    assert_eq!(j.join().unwrap(), Error::Tls);
}
#[test]
fn actual_https_wrong_task_no_archive_and_no_false_success() {
    let (s, p, e) = session();
    let (wc, ws) = pair();
    let (dc, ds) = pair();
    let j = thread::spawn(move || {
        let c = AtomicBool::new(false);
        let pending = s.offer(ws, |_| true, prepared(), "fixture", &c).unwrap();
        let download = s.accept_download(ds, |_| true, &c).unwrap();
        pending.wait_decision(&c).unwrap().transfer(download, &c)
    });
    let tls = p.connect(wc).unwrap();
    let (mut ws, _) = tungstenite::client(format!("wss://{e}/websocket"), tls).unwrap();
    assert!(
        ws.read()
            .unwrap()
            .into_text()
            .unwrap()
            .starts_with("action:0:versionNegotiation?")
    );
    ws.send(Message::text(
        r#"ack:0:versionNegotiation?{"version":1,"threadLimit":1}"#,
    ))
    .unwrap();
    assert!(
        ws.read()
            .unwrap()
            .into_text()
            .unwrap()
            .starts_with("action:1:sendRequest?")
    );
    let mut tls = p.connect(dc).unwrap();
    ws.send(Message::text("ack:1:sendRequest")).unwrap();
    write!(
        tls,
        "GET /download?taskId=wrong HTTP/1.1\r\nHost: {e}\r\n\r\n"
    )
    .unwrap();
    tls.flush().unwrap();
    let mut body = Vec::new();
    let _ = tls.read_to_end(&mut body);
    assert!(body.is_empty());
    assert_eq!(j.join().unwrap(), Err(Error::Protocol));
}
#[test]
fn snapshot_is_authorized_bytes_even_if_source_changes_after_selection() {
    let mut f = input();
    let selected = PreparedFile::from_selected(
        f.try_clone().unwrap(),
        entry(),
        "application/octet-stream",
        true,
    )
    .unwrap();
    f.seek(SeekFrom::Start(0)).unwrap();
    f.write_all(b"different bytes").unwrap();
    let (s, p, e) = session();
    let (wc, ws) = pair();
    let (dc, ds) = pair();
    let root = tempfile::tempdir().unwrap();
    fs::set_permissions(root.path(), fs::Permissions::from_mode(0o700)).unwrap();
    let j = thread::spawn(move || {
        let c = AtomicBool::new(false);
        let pending = s.offer(ws, |_| true, selected, "fixture", &c).unwrap();
        let d = s.accept_download(ds, |_| true, &c).unwrap();
        pending.wait_decision(&c).unwrap().transfer(d, &c)
    });
    let c = AtomicBool::new(false);
    native_receive::open(&p, e, wc, &c)
        .unwrap()
        .receive_expected(
            dc,
            PrivateRoot::from_handle(File::open(root.path()).unwrap()).unwrap(),
            entry(),
            true,
            "batch",
            &c,
        )
        .unwrap();
    assert_eq!(
        fs::read(root.path().join("batch/fixture.bin")).unwrap(),
        BODY
    );
    assert_eq!(j.join().unwrap(), Ok(Outcome::PeerReportedSuccess));
}
#[test]
fn early_peer_success_cannot_become_transfer_success() {
    let (s, p, e) = session();
    let (wc, ws) = pair();
    let j = thread::spawn(move || {
        let c = AtomicBool::new(false);
        s.offer(ws, |_| true, prepared(), "fixture", &c)
            .unwrap()
            .wait_decision(&c)
            .err()
            .unwrap()
    });
    let tls = p.connect(wc).unwrap();
    let (mut ws, _) = tungstenite::client(format!("wss://{e}/websocket"), tls).unwrap();
    let _ = ws.read().unwrap();
    ws.send(Message::text(r#"ack:0:versionNegotiation?{"version":1}"#))
        .unwrap();
    let text = ws.read().unwrap().into_text().unwrap();
    let req: serde_json::Value = serde_json::from_str(text.split_once('?').unwrap().1).unwrap();
    let id = req["taskId"].as_str().unwrap();
    let st = serde_json::json!({"taskId":id,"type":1});
    ws.send(Message::text(format!("action:7:status?{st}")))
        .unwrap();
    assert_eq!(j.join().unwrap(), Error::Protocol);
}
#[test]
fn cancellation_after_ack_before_http_never_sends_archive() {
    let (s, p, e) = session();
    let (wc, ws) = pair();
    let (dc, ds) = pair();
    let j = thread::spawn(move || {
        let c = AtomicBool::new(false);
        let pending = s.offer(ws, |_| true, prepared(), "fixture", &c).unwrap();
        let d = s.accept_download(ds, |_| true, &c).unwrap();
        let accepted = pending.wait_decision(&c).unwrap();
        c.store(true, std::sync::atomic::Ordering::Release);
        accepted.transfer(d, &c)
    });
    let tls = p.connect(wc).unwrap();
    let (mut ws, _) = tungstenite::client(format!("wss://{e}/websocket"), tls).unwrap();
    let _ = ws.read().unwrap();
    ws.send(Message::text(r#"ack:0:versionNegotiation?{"version":1}"#))
        .unwrap();
    let _ = ws.read().unwrap();
    let mut tls = p.connect(dc).unwrap();
    ws.send(Message::text("ack:1:sendRequest")).unwrap();
    let mut body = Vec::new();
    let _ = tls.read_to_end(&mut body);
    assert!(body.is_empty());
    assert_eq!(j.join().unwrap(), Err(Error::Cancelled));
}
