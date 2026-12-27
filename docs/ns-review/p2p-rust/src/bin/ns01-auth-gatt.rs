//! Private one-shot IPC entry point for an authenticated BlueZ GATT gate.
//! stdout emits only the fresh PUBLIC key and then a fixed status; no credentials.
//! Running without exact authorized flag emits no public key and refuses input.
use ns01_offline_p2p::mta_reference::AuthGattWindow;
use std::{
    io::{self, Read, Write},
    os::{fd::FromRawFd, unix::net::UnixDatagram},
};
use zeroize::Zeroizing;
fn run() -> Option<()> {
    let mut args = std::env::args_os().skip(1);
    if args.next().as_deref()
        != Some(std::ffi::OsStr::new(
            "--authorized-selected-authenticated-gatt",
        ))
    {
        return None;
    }
    // Optional private connected Unix datagram owned by supervised parent.
    // No credential output on stdout, under any invocation.
    let mut local_schema_review = false;
    let mut honor_ble_protected = false;
    let fd = match args.next() {
        None => None,
        Some(x) if x == "--private-trial-handoff-fd" => {
            let fd = args.next()?.to_str()?.parse::<i32>().ok()?;
            if fd < 3 {
                return None;
            }
            for x in args.by_ref() {
                if x == "--local-schema-on-shape-reject" && !local_schema_review {
                    local_schema_review = true
                } else if x == "--explicit-honor-ble-protected-g7" && !honor_ble_protected {
                    honor_ble_protected = true
                } else {
                    return None;
                }
            }
            Some(fd)
        }
        _ => return None,
    };
    let handoff = if let Some(fd) = fd {
        let mut domain = 0i32;
        let mut dl = std::mem::size_of::<i32>() as libc::socklen_t;
        let mut kind = 0i32;
        let mut kl = dl;
        if unsafe {
            libc::getsockopt(
                fd,
                libc::SOL_SOCKET,
                libc::SO_DOMAIN,
                (&mut domain as *mut i32).cast(),
                &mut dl,
            )
        } != 0
            || unsafe {
                libc::getsockopt(
                    fd,
                    libc::SOL_SOCKET,
                    libc::SO_TYPE,
                    (&mut kind as *mut i32).cast(),
                    &mut kl,
                )
            } != 0
            || domain != libc::AF_UNIX
            || kind != libc::SOCK_DGRAM
        {
            return None;
        }
        let s = unsafe { UnixDatagram::from_raw_fd(fd) };
        s.peer_addr().ok()?;
        Some(s)
    } else {
        None
    };
    let win = AuthGattWindow::begin(true).ok()?;
    let mut stdout = io::stdout().lock();
    let key = win.public_der();
    stdout.write_all(&(key.len() as u16).to_be_bytes()).ok()?;
    stdout.write_all(key).ok()?;
    stdout.flush().ok()?;
    let mut stdin = io::stdin().lock();
    let mut head = [0u8; 2];
    stdin.read_exact(&mut head).ok()?;
    let n = u16::from_be_bytes(head) as usize;
    if !(1..=4096).contains(&n) {
        return None;
    }
    let mut input = Zeroizing::new(vec![0; n]);
    stdin.read_exact(&mut input).ok()?;
    if !matches!(stdin.read(&mut [0u8; 1]), Ok(0)) {
        return None;
    }
    // Parent writes only following authenticated GATT callback. No network
    // or transport entry exists here yet, so decoded credentials are dropped.
    let diagnostic = ns01_offline_p2p::diagnostic::classify_callback(
        Zeroizing::new(input.to_vec()),
        win.public_der(),
    );
    let variant = ns01_offline_p2p::schema_variants::inspect(
        Zeroizing::new(input.to_vec()),
        win.public_der(),
    );
    // User-authorized local review is prepared only for a shape mismatch.
    // The decoder may subsequently succeed for documented wrapped canonical
    // fields; in that case do not emit the schema review at all.
    let mut schema_text = Zeroizing::new(Vec::new());
    if local_schema_review
        && diagnostic.stage == ns01_offline_p2p::diagnostic::Stage::JsonObjectSchemaMismatch
    {
        ns01_offline_p2p::schema_review::write_local_review(&input, true, &mut *schema_text)
            .ok()?;
    }
    // Select exact empty-key variant before attempting any cryptography.
    // A failed nonempty-key/ECDH reference request never falls back here.
    let honor_exact = ns01_offline_p2p::mta_reference::is_exact_honor_g7(&input);
    // No raw values in report. Compute only for the exact known field layout,
    // and only for the separately authorized Honor mode.
    let honor_range = if honor_exact && honor_ble_protected {
        ns01_offline_p2p::honor_range_diagnostic::inspect(&input)
    } else {
        None
    };
    let decoded = if honor_exact {
        win.decode_honor_g7(true, honor_ble_protected, input)
    } else {
        win.decode(true, input)
    };
    let fixed = match decoded {
        Ok(params) => {
            if let Some(ref s) = handoff {
                let mut frame = Zeroizing::new(Vec::with_capacity(128));
                frame.extend_from_slice(if params.frequency().is_some() {
                    b"P2P2"
                } else {
                    b"P2P1"
                });
                frame.extend_from_slice(&[params.ssid().len() as u8, params.psk().len() as u8]);
                frame.extend_from_slice(&params.port().to_be_bytes());
                if let Some(f) = params.frequency() {
                    frame.extend_from_slice(&f.to_be_bytes());
                }
                frame.extend_from_slice(params.mac().as_bytes());
                frame.extend_from_slice(params.ssid().as_bytes());
                frame.extend_from_slice(params.psk().as_bytes());
                if s.send(&frame).ok() != Some(frame.len()) {
                    return None;
                }
            }
            if honor_exact {
                "ValidatedHonorBleParameters"
            } else {
                "ValidatedTemporaryParameters"
            }
        }
        Err(reason) => {
            writeln!(
                stdout,
                "Rejected:{:?}:{:?}:{:?}:{}:{}:{}",
                reason,
                diagnostic.stage,
                diagnostic.key_format,
                diagnostic.ciphertext_shape,
                diagnostic.unknown_fields,
                diagnostic.prefixed_json_candidate
            )
            .ok()?;
            if let Some(v) = variant {
                writeln!(stdout,"VARIANT key={:?},{:?},{:?},{:?} ssid={:?},{:?},{:?} psk={:?},{:?},{:?} mac={:?},{:?},{:?} port={:?} id={:?} cat={:?} unknown={} duplicate={}",
                    v.key.value_type,v.key.length,v.key.encoding,v.key.public_kind,
                    v.ssid.value_type,v.ssid.length,v.ssid.encoding,v.psk.value_type,v.psk.length,v.psk.encoding,
                    v.mac.value_type,v.mac.length,v.mac.encoding,v.port_type,v.id_type,v.cat_share_type,v.unknown,v.duplicate_known).ok()?;
            }
            if let Some(r) = honor_range {
                writeln!(stdout,"HONOR_RANGE key={:?} id={:?} ssid={:?} psk={:?} mac_format={:?} mac_validity={:?} port={:?} freq={:?}",
                    r.key,r.id,r.ssid,r.psk,r.mac_format,r.mac_validity,r.port,r.frequency).ok()?;
            }
            // Shape rejection happens before ECDH/decrypt; this optional review
            // has no network handoff. Do not emit if crypto/range failed.
            if local_schema_review && reason == ns01_offline_p2p::mta_reference::AuthDecode::Shape {
                stdout.write_all(&schema_text).ok()?;
            }
            return Some(());
        }
    };
    writeln!(stdout, "{fixed}").ok()?;
    Some(())
}
fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    if run().is_none() {
        std::process::exit(2);
    }
}
