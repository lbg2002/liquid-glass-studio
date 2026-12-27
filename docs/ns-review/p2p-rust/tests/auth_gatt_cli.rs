use base64::{Engine, engine::general_purpose::STANDARD};
use openssl::{
    derive::Deriver,
    ec::{EcGroup, EcKey},
    nid::Nid,
    pkey::PKey,
    symm::{Cipher, encrypt},
};
use std::{
    io::{Read, Write},
    process::{Command, Stdio},
};
use zeroize::Zeroizing;

const BIN: &str = env!("CARGO_BIN_EXE_ns01-auth-gatt");
#[test]
fn default_refuses_and_requires_exact_flag() {
    for args in [
        vec![],
        vec!["--authorized-selected-authenticated-gatt", "extra"],
    ] {
        let out = Command::new(BIN).args(args).output().unwrap();
        assert!(!out.status.success());
        assert!(out.stdout.is_empty());
    }
}

#[test]
fn actual_ipc_one_authenticated_fixture_no_private_values_returned() {
    let mut child = Command::new(BIN)
        .arg("--authorized-selected-authenticated-gatt")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let mut out = child.stdout.take().unwrap();
    let mut hdr = [0u8; 2];
    out.read_exact(&mut hdr).unwrap();
    let n = u16::from_be_bytes(hdr) as usize;
    assert!((1..=128).contains(&n));
    let mut local = vec![0; n];
    out.read_exact(&mut local).unwrap();
    let local = PKey::public_key_from_der(&local).unwrap();
    let group = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap();
    let peer = PKey::from_ec_key(EcKey::generate(&group).unwrap()).unwrap();
    let mut d = Deriver::new(&peer).unwrap();
    d.set_peer(&local).unwrap();
    let k = Zeroizing::new(d.derive_to_vec().unwrap());
    let encl = |s: &str| {
        STANDARD.encode(
            encrypt(
                Cipher::aes_256_ctr(),
                &k,
                Some(b"0102030405060708"),
                s.as_bytes(),
            )
            .unwrap(),
        )
    };
    let payload=Zeroizing::new(serde_json::json!({
        "id":"synthetic","ssid":encl("DIRECT-Fixture"),"psk":encl("synthetic-password"),
        "mac":encl("02:00:00:00:00:01"),"port":12345,"key":STANDARD.encode(peer.public_key_to_der().unwrap())
    }).to_string().into_bytes());
    let mut input = child.stdin.take().unwrap();
    input
        .write_all(&(payload.len() as u16).to_be_bytes())
        .unwrap();
    input.write_all(&payload).unwrap();
    drop(input);
    let mut result = String::new();
    out.read_to_string(&mut result).unwrap();
    assert!(child.wait().unwrap().success());
    assert_eq!(result, "ValidatedTemporaryParameters\n");
}

#[test]
fn explicit_private_handoff_only_to_inherited_datagram() {
    use std::{
        os::{
            fd::AsRawFd,
            unix::{net::UnixDatagram, process::CommandExt},
        },
        time::Duration,
    };
    let (receiver, sender) = UnixDatagram::pair().unwrap();
    receiver
        .set_read_timeout(Some(Duration::from_secs(2)))
        .unwrap();
    let fd = sender.as_raw_fd();
    let mut cmd = Command::new(BIN);
    cmd.args([
        "--authorized-selected-authenticated-gatt",
        "--private-trial-handoff-fd",
        &fd.to_string(),
    ])
    .stdin(Stdio::piped())
    .stdout(Stdio::piped())
    .stderr(Stdio::null());
    unsafe {
        cmd.pre_exec(move || {
            if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let mut child = cmd.spawn().unwrap();
    drop(sender);
    let mut out = child.stdout.take().unwrap();
    let mut hdr = [0; 2];
    out.read_exact(&mut hdr).unwrap();
    let mut der = vec![0; u16::from_be_bytes(hdr) as usize];
    out.read_exact(&mut der).unwrap();
    let local = PKey::public_key_from_der(&der).unwrap();
    let group = EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap();
    let peer = PKey::from_ec_key(EcKey::generate(&group).unwrap()).unwrap();
    let mut d = Deriver::new(&peer).unwrap();
    d.set_peer(&local).unwrap();
    let k = Zeroizing::new(d.derive_to_vec().unwrap());
    let wrap = |s: String| {
        let mut out = String::new();
        for line in s.as_bytes().chunks(76) {
            out.push_str(std::str::from_utf8(line).unwrap());
            out.push('\n');
        }
        out
    };
    let enc = |s: &str| {
        wrap(
            STANDARD.encode(
                encrypt(
                    Cipher::aes_256_ctr(),
                    &k,
                    Some(b"0102030405060708"),
                    s.as_bytes(),
                )
                .unwrap(),
            ),
        )
    };
    let payload=Zeroizing::new(serde_json::json!({"ssid":enc("DIRECT-Fixture"),"psk":enc("synthetic-password"),
        "mac":enc("02:00:00:00:00:01"),"port":12345,"key":wrap(STANDARD.encode(peer.public_key_to_der().unwrap()))}).to_string().into_bytes());
    let mut input = child.stdin.take().unwrap();
    input
        .write_all(&(payload.len() as u16).to_be_bytes())
        .unwrap();
    input.write_all(&payload).unwrap();
    drop(input);
    let mut frame = Zeroizing::new([0u8; 128]);
    let n = receiver.recv(&mut *frame).unwrap();
    assert_eq!(&frame[..4], b"P2P1");
    assert_eq!(n, 25 + 14 + 18);
    assert_eq!(&frame[8..25], b"02:00:00:00:00:01");
    let mut status = String::new();
    out.read_to_string(&mut status).unwrap();
    assert_eq!(status, "ValidatedTemporaryParameters\n");
    assert!(child.wait().unwrap().success());
}

#[test]
fn shape_reject_variant_and_local_schema_review_are_separately_scoped() {
    use std::{
        os::{
            fd::AsRawFd,
            unix::{net::UnixDatagram, process::CommandExt},
        },
        time::Duration,
    };
    for allowed in [false, true] {
        let (receiver, sender) = UnixDatagram::pair().unwrap();
        receiver
            .set_read_timeout(Some(Duration::from_millis(100)))
            .unwrap();
        let fd = sender.as_raw_fd();
        let mut cmd = Command::new(BIN);
        cmd.args([
            "--authorized-selected-authenticated-gatt",
            "--private-trial-handoff-fd",
            &fd.to_string(),
        ]);
        if allowed {
            cmd.arg("--local-schema-on-shape-reject");
        }
        cmd.stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        unsafe {
            cmd.pre_exec(move || {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = cmd.spawn().unwrap();
        drop(sender);
        let mut out = child.stdout.take().unwrap();
        let mut hdr = [0; 2];
        out.read_exact(&mut hdr).unwrap();
        let mut pubkey = vec![0; u16::from_be_bytes(hdr) as usize];
        out.read_exact(&mut pubkey).unwrap();
        let payload=br#"{"key":"DO_NOT_ECHO","unknownVersion":true,"alice@example.com":"PRIVATE","nested":{"privateInner":"PRIVATE"}}"#;
        let mut input = child.stdin.take().unwrap();
        input
            .write_all(&(payload.len() as u16).to_be_bytes())
            .unwrap();
        input.write_all(payload).unwrap();
        drop(input);
        let mut text = String::new();
        out.read_to_string(&mut text).unwrap();
        assert!(child.wait().unwrap().success());
        assert!(text.contains("Rejected:Shape:JsonObjectSchemaMismatch"));
        assert!(text.contains("VARIANT key=String,"));
        assert_eq!(
            text.contains("LOCAL_SCHEMA_FIELD unknownVersion Boolean"),
            allowed
        );
        assert_eq!(
            text.contains("LOCAL_SCHEMA_FIELD [redacted] String"),
            allowed
        );
        for private in [
            "DO_NOT_ECHO",
            "PRIVATE",
            "alice@example.com",
            "privateInner",
        ] {
            assert!(!text.contains(private))
        }
        let mut frame = [0; 128];
        assert!(receiver.recv(&mut frame).is_err());
    }
}

#[test]
fn honor_exact_g7_requires_separate_flag_no_nonempty_key_fallback_and_private_freq() {
    use std::{
        os::{
            fd::AsRawFd,
            unix::{net::UnixDatagram, process::CommandExt},
        },
        time::Duration,
    };
    for (allow, key, good) in [
        (false, "", false),
        (true, "", true),
        (true, "invalid", false),
    ] {
        let (receiver, sender) = UnixDatagram::pair().unwrap();
        receiver
            .set_read_timeout(Some(Duration::from_millis(150)))
            .unwrap();
        let fd = sender.as_raw_fd();
        let mut cmd = Command::new(BIN);
        cmd.args([
            "--authorized-selected-authenticated-gatt",
            "--private-trial-handoff-fd",
            &fd.to_string(),
        ]);
        if allow {
            cmd.arg("--explicit-honor-ble-protected-g7");
        }
        cmd.stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        unsafe {
            cmd.pre_exec(move || {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = cmd.spawn().unwrap();
        drop(sender);
        let mut out = child.stdout.take().unwrap();
        let mut length = [0; 2];
        out.read_exact(&mut length).unwrap();
        let mut public = vec![0; u16::from_be_bytes(length) as usize];
        out.read_exact(&mut public).unwrap();
        // Entirely synthetic. Base64-looking PSK intentionally remains raw.
        let payload = Zeroizing::new(
            serde_json::json!({"id":"","mac":"021324354657",
            "port":4321,"freq":5180,"ssid":"DIRECT-Fixture","psk":"AbCd1234","key":key})
            .to_string()
            .into_bytes(),
        );
        let mut input = child.stdin.take().unwrap();
        input
            .write_all(&(payload.len() as u16).to_be_bytes())
            .unwrap();
        input.write_all(&payload).unwrap();
        drop(input);
        let mut status = String::new();
        out.read_to_string(&mut status).unwrap();
        assert!(child.wait().unwrap().success());
        let mut frame = Zeroizing::new([0; 128]);
        if good {
            assert_eq!(status, "ValidatedHonorBleParameters\n");
            let n = receiver.recv(&mut *frame).unwrap();
            assert_eq!(&frame[..4], b"P2P2");
            assert_eq!(u32::from_be_bytes(frame[8..12].try_into().unwrap()), 5180);
            assert_eq!(&frame[12..29], b"02:13:24:35:46:57");
            assert_eq!(&frame[n - 8..n], b"AbCd1234");
        } else {
            assert!(status.starts_with("Rejected:"));
            assert!(receiver.recv(&mut *frame).is_err());
        }
        for private in ["DIRECT-Fixture", "AbCd1234", "02:13:24:35:46:57"] {
            assert!(!status.contains(private))
        }
    }
}
