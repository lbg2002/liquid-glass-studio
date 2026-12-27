mod support;
use ns01_offline_p2p::{
    native_receive::{self, Error},
    receive_fixture::{Commit, Entry, PrivateRoot},
    session_tls::SessionPin,
};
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
    fs::{self, File},
    io::{BufRead, BufReader, Cursor, Write},
    net::SocketAddrV4,
    os::unix::fs::PermissionsExt,
    sync::atomic::AtomicBool,
    thread,
    time::Duration,
};
use tungstenite::Message;
const BODY: &[u8] = b"synthetic public-wire test file";
fn cert() -> (X509, PKey<Private>) {
    let k = PKey::from_rsa(Rsa::generate(2048).unwrap()).unwrap();
    let mut n = X509NameBuilder::new().unwrap();
    n.append_entry_by_text("CN", "fixture-only").unwrap();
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
fn acceptor(c: &X509, k: &PKey<Private>) -> SslAcceptor {
    let mut a = SslAcceptor::mozilla_intermediate_v5(SslMethod::tls_server()).unwrap();
    a.set_certificate(c).unwrap();
    a.set_private_key(k).unwrap();
    a.build()
}
fn pair() -> (support::Stream, support::Stream) {
    support::pair(Duration::from_secs(3))
}
fn ws_server(
    c: &X509,
    k: &PKey<Private>,
    expect_success: bool,
) -> (support::Stream, thread::JoinHandle<()>) {
    let (cl, srv) = pair();
    let a = acceptor(c, k);
    let j = thread::spawn(move || {
        let stream = a.accept(srv).unwrap();
        let mut ws = tungstenite::accept_hdr(
            stream,
            |request: &tungstenite::handshake::server::Request,
             response: tungstenite::handshake::server::Response| {
                assert_eq!(request.uri().path(), "/websocket");
                Ok(response)
            },
        )
        .unwrap();
        ws.send(Message::text(
            r#"action:1:versionNegotiation?{"version":1,"versions":[1]}"#,
        ))
        .unwrap();
        assert_eq!(
            ws.read().unwrap().into_text().unwrap(),
            r#"ack:1:versionNegotiation?{"version":1,"threadLimit":1}"#
        );
        let request = serde_json::json!({"taskId":"fixture123","senderName":"fixture","fileName":"fixture.bin","mimeType":"application/octet-stream","fileCount":1,"totalSize":BODY.len()});
        ws.send(Message::text(format!("action:2:sendRequest?{request}")))
            .unwrap();
        if expect_success {
            assert_eq!(ws.read().unwrap().into_text().unwrap(), "ack:2:sendRequest");
            let status = ws.read().unwrap().into_text().unwrap();
            assert!(status.starts_with("action:1:status?") && status.contains("\"type\":1"));
        } else {
            // A valid explicit rejection, an early abort before ack, or a download
            // integrity failure may close without success. Never report success.
            while let Ok(msg) = ws.read() {
                if let Ok(t) = msg.into_text() {
                    assert!(!t.contains("\"type\":1"));
                }
            }
        }
    });
    (cl, j)
}
fn zip_data(name: &str, body: &[u8]) -> Vec<u8> {
    let mut w = zip::ZipWriter::new(Cursor::new(Vec::new()));
    w.start_file(
        name,
        zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Deflated),
    )
    .unwrap();
    w.write_all(body).unwrap();
    w.finish().unwrap().into_inner()
}
// Android ZipOutputStream writes to a non-seekable HTTP response.
// CRC and sizes follow the compressed payload in a data descriptor.
fn streamed_zip() -> Vec<u8> {
    let mut w = zip::ZipWriter::new_stream(Vec::new());
    w.start_file(
        "0/fixture.bin",
        zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Deflated),
    )
    .unwrap();
    w.write_all(BODY).unwrap();
    let bytes = w.finish().unwrap().into_inner();
    assert_ne!(bytes[6] & 8, 0);
    bytes
}

fn http_server(
    c: &X509,
    k: &PKey<Private>,
    archive: Vec<u8>,
    chunked: bool,
    expect_tls: bool,
) -> (support::Stream, thread::JoinHandle<()>) {
    let (cl, srv) = pair();
    let a = acceptor(c, k);
    let j = thread::spawn(move || {
        let tls = match a.accept(srv) {
            Ok(s) if expect_tls => s,
            Err(_) if !expect_tls => return,
            _ => panic!("unexpected TLS result"),
        };
        let mut reader = BufReader::new(tls);
        let mut line = String::new();
        reader.read_line(&mut line).unwrap();
        assert_eq!(line, "GET /download?taskId=fixture123 HTTP/1.1\r\n");
        loop {
            line.clear();
            reader.read_line(&mut line).unwrap();
            if line == "\r\n" {
                break;
            }
        }
        let mut s = reader.into_inner();
        if chunked {
            s.write_all(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                .unwrap();
            for chunk in archive.chunks(17) {
                write!(s, "{:x}\r\n", chunk.len()).unwrap();
                s.write_all(chunk).unwrap();
                s.write_all(b"\r\n").unwrap();
            }
            s.write_all(b"0\r\n\r\n").unwrap();
        } else {
            write!(
                s,
                "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n",
                archive.len()
            )
            .unwrap();
            s.write_all(&archive).unwrap();
        }
        s.flush().unwrap();
    });
    (cl, j)
}
fn fixture() -> Entry {
    Entry {
        name: "fixture.bin".into(),
        size: BODY.len() as u64,
        sha256: sha256(BODY),
    }
}
fn root() -> (tempfile::TempDir, PrivateRoot) {
    let t = tempfile::tempdir().unwrap();
    fs::set_permissions(t.path(), fs::Permissions::from_mode(0o700)).unwrap();
    let h = PrivateRoot::from_handle(File::open(t.path()).unwrap()).unwrap();
    (t, h)
}
fn pin(c: &X509) -> SessionPin {
    let der = c.to_der().unwrap();
    let digest = sha256(&der);
    SessionPin::from_confirmed_certificate(der, digest, true).unwrap()
}
fn endpoint() -> SocketAddrV4 {
    "192.0.2.1:43210".parse().unwrap()
}
#[test]
fn public_reference_wire_two_pinned_tls_sessions_zip_and_checksum() {
    let (c, k) = cert();
    let pin = pin(&c);
    for chunked in [false, true] {
        let (t, h) = root();
        let cancel = AtomicBool::new(false);
        let (ws, w) = ws_server(&c, &k, true);
        let pending = native_receive::open(&pin, endpoint(), ws, &cancel).unwrap();
        assert_eq!(pending.offered_file(), ("fixture.bin", BODY.len() as u64));
        let (http, d) = http_server(
            &c,
            &k,
            if chunked {
                streamed_zip()
            } else {
                zip_data("fixture.bin", BODY)
            },
            chunked,
            true,
        );
        assert_eq!(
            pending
                .receive_expected(http, h, fixture(), true, "batch", &cancel)
                .unwrap(),
            native_receive::Outcome {
                commit: Commit::Published,
                sender_notified: true
            }
        );
        assert_eq!(fs::read(t.path().join("batch/fixture.bin")).unwrap(), BODY);
        w.join().unwrap();
        d.join().unwrap();
    }
}
#[test]
fn bad_hash_traversal_and_changed_certificate_fail_without_publication() {
    let (c, k) = cert();
    let pin = pin(&c);
    let (other, other_key) = cert();
    for case in 0..5 {
        let (t, h) = root();
        let cancel = AtomicBool::new(false);
        let (ws, w) = ws_server(&c, &k, false);
        let pending = native_receive::open(&pin, endpoint(), ws, &cancel).unwrap();
        let mut expected = fixture();
        if case == 0 {
            expected.sha256 = [0; 32]
        }
        let mut zip = zip_data(
            if case == 1 {
                "../fixture.bin"
            } else {
                "fixture.bin"
            },
            BODY,
        );
        if case == 3 {
            // Only the local header disagrees. Central name and hash are valid.
            zip[30..33].copy_from_slice(b"../");
        }
        if case == 4 {
            zip = streamed_zip();
            let cd =
                u32::from_le_bytes(zip[zip.len() - 6..zip.len() - 2].try_into().unwrap()) as usize;
            // Corrupt only the descriptor's size, leaving the data untouched.
            zip[cd - 1] ^= 1;
        }
        let (http, d) = if case == 2 {
            http_server(&other, &other_key, zip, false, false)
        } else {
            http_server(&c, &k, zip, false, true)
        };
        let result = pending.receive_expected(http, h, expected, true, "batch", &cancel);
        assert!(matches!(
            result,
            Err(Error::Storage | Error::Archive | Error::Tls)
        ));
        assert_eq!(fs::read_dir(t.path()).unwrap().count(), 0);
        w.join().unwrap();
        d.join().unwrap();
    }
}
#[test]
fn explicit_consent_and_exact_local_expectation_required() {
    let (c, k) = cert();
    let pin = pin(&c);
    for approved in [false, true] {
        let (t, h) = root();
        let cancel = AtomicBool::new(false);
        let (ws, w) = ws_server(&c, &k, false);
        let pending = native_receive::open(&pin, endpoint(), ws, &cancel).unwrap();
        let (http, _unused) = pair();
        let mut expected = fixture();
        expected.name = "other.bin".into();
        let r = pending.receive_expected(http, h, expected, approved, "batch", &cancel);
        assert!(matches!(r, Err(Error::Consent | Error::UnexpectedFile)));
        assert_eq!(fs::read_dir(t.path()).unwrap().count(), 0);
        w.join().unwrap();
    }
}

#[test]
fn actual_private_trial_entrypoint_scm_rights_loopback_fixture() {
    use std::{
        net::{TcpListener, TcpStream},
        os::{
            fd::AsRawFd,
            unix::{net::UnixDatagram, process::CommandExt},
        },
        process::{Command, Stdio},
    };
    let (c, k) = cert();
    let fingerprint = sha256(&c.to_der().unwrap())
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect::<String>();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let ep = match listener.local_addr().unwrap() {
        std::net::SocketAddr::V4(a) => a,
        _ => unreachable!(),
    };
    let a = acceptor(&c, &k);
    let server = thread::spawn(move || {
        let (s, _) = listener.accept().unwrap();
        assert!(a.accept(s).is_err());
        let (s, _) = listener.accept().unwrap();
        let aa = a.clone();
        let ws = thread::spawn(move || {
            let stream = aa.accept(s).unwrap();
            let mut ws = tungstenite::accept(stream).unwrap();
            ws.send(Message::text(
                r#"action:1:versionNegotiation?{"version":1}"#,
            ))
            .unwrap();
            assert!(
                ws.read()
                    .unwrap()
                    .into_text()
                    .unwrap()
                    .starts_with("ack:1:versionNegotiation")
            );
            let req = serde_json::json!({"id":"fixture123","senderName":"fixture","fileName":"fixture.bin","mimeType":"application/octet-stream","fileCount":1,"totalSize":BODY.len()});
            ws.send(Message::text(format!("action:2:sendRequest?{req}")))
                .unwrap();
            assert_eq!(ws.read().unwrap().into_text().unwrap(), "ack:2:sendRequest");
            assert!(
                ws.read()
                    .unwrap()
                    .into_text()
                    .unwrap()
                    .contains("\"type\":1")
            );
        });
        let (s, _) = listener.accept().unwrap();
        let tls = a.accept(s).unwrap();
        let mut rd = BufReader::new(tls);
        loop {
            let mut l = String::new();
            rd.read_line(&mut l).unwrap();
            if l == "\r\n" {
                break;
            }
        }
        let mut tls = rd.into_inner();
        let archive = zip_data("fixture.bin", BODY);
        write!(
            tls,
            "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n",
            archive.len()
        )
        .unwrap();
        tls.write_all(&archive).unwrap();
        ws.join().unwrap();
    });
    let (ctl, child_ctl) = UnixDatagram::pair().unwrap();
    ctl.set_read_timeout(Some(Duration::from_secs(5))).unwrap();
    let fd = child_ctl.as_raw_fd();
    let (t, _) = root();
    let digest = sha256(BODY)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect::<String>();
    let mut cmd = Command::new(env!("CARGO_BIN_EXE_ns01-native-trial"));
    cmd.args([
        "--offline-loopback-fixture",
        &fd.to_string(),
        "fixture.bin",
        &BODY.len().to_string(),
        &digest,
        t.path().to_str().unwrap(),
    ])
    .stdin(Stdio::piped())
    .stdout(Stdio::piped())
    .stderr(Stdio::piped());
    unsafe {
        cmd.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = cmd.spawn().unwrap();
    drop(child_ctl);
    let mut out = BufReader::new(child.stdout.take().unwrap());
    let transfer = || {
        let mut b = [0u8; 1];
        assert_eq!(ctl.recv(&mut b).unwrap(), 1);
        assert_eq!(&b, b"C");
        let s = TcpStream::connect(ep).unwrap();
        // Reproduce the flag passed by a Python timeout-mode connector.
        s.set_nonblocking(true).unwrap();
        let mut data = [b'F', 127, 0, 0, 1, 0, 0];
        data[5..].copy_from_slice(&ep.port().to_be_bytes());
        let mut ancillary = [0usize; 8];
        let mut iov = libc::iovec {
            iov_base: data.as_mut_ptr().cast(),
            iov_len: data.len(),
        };
        unsafe {
            let mut msg: libc::msghdr = std::mem::zeroed();
            msg.msg_iov = &mut iov;
            msg.msg_iovlen = 1;
            msg.msg_control = ancillary.as_mut_ptr().cast();
            msg.msg_controllen = libc::CMSG_SPACE(std::mem::size_of::<i32>() as u32) as usize;
            let c = libc::CMSG_FIRSTHDR(&msg);
            (*c).cmsg_level = libc::SOL_SOCKET;
            (*c).cmsg_type = libc::SCM_RIGHTS;
            (*c).cmsg_len = libc::CMSG_LEN(std::mem::size_of::<i32>() as u32) as usize;
            std::ptr::write_unaligned(libc::CMSG_DATA(c).cast::<i32>(), s.as_raw_fd());
            assert_eq!(libc::sendmsg(ctl.as_raw_fd(), &msg, 0), data.len() as isize);
        }
    };
    transfer();
    let mut line = String::new();
    out.read_line(&mut line).unwrap();
    assert_eq!(line.trim(), format!("PIN_REQUIRED={fingerprint}"));
    writeln!(child.stdin.as_mut().unwrap(), "PIN={fingerprint}").unwrap();
    transfer();
    transfer();
    for marker in [
        "TLS_PIN=confirmed",
        "WSS_FIXTURE_REQUEST=matched",
        "LOCAL_PUBLISHED=true sender_notified=true",
    ] {
        line.clear();
        out.read_line(&mut line).unwrap();
        assert_eq!(line.trim(), marker);
    }
    assert!(child.wait().unwrap().success());
    server.join().unwrap();
    assert_eq!(
        fs::read(t.path().join("received/fixture.bin")).unwrap(),
        BODY
    );
}
