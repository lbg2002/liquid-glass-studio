//! One-shot bounded stdin classifier. Caller owns authorization and timeout.
//! No actual GATT, networking, keys/secrets from files, or input diagnostics.
use ns01_offline_p2p::{Candidate, Observation, ShapeWindow};
use std::io::{self, Read, Write};
use zeroize::Zeroizing;

fn blocked(result: Candidate) -> Observation {
    Observation {
        result,
        public_key_present: false,
        public_key_valid: false,
        ciphertext_shape: false,
        unknown_fields: false,
    }
}
fn read_frame(mut r: impl Read) -> Option<(Vec<u8>, Zeroizing<Vec<u8>>)> {
    // [u16 BE local PUBLIC DER length][u16 BE request length][public DER][payload]
    let mut header = [0u8; 4];
    if r.read_exact(&mut header).is_err() {
        return None;
    }
    let pub_len = u16::from_be_bytes([header[0], header[1]]) as usize;
    let wire_len = u16::from_be_bytes([header[2], header[3]]) as usize;
    if !(1..=128).contains(&pub_len) || !(1..=4096).contains(&wire_len) {
        return None;
    }
    let mut public = vec![0u8; pub_len];
    let mut wire = Zeroizing::new(vec![0u8; wire_len]);
    if r.read_exact(&mut public).is_err() || r.read_exact(&mut wire).is_err() {
        return None;
    }
    let mut extra = Zeroizing::new([0u8; 1]);
    if !matches!(r.read(&mut *extra), Ok(0)) {
        return None;
    }
    Some((public,wire))
}
fn output(o: &Observation) -> io::Result<()> {
    // All fields are fixed enums or booleans; no diagnostic/error text.
    writeln!(
        io::stdout().lock(),
        "{{\"result\":\"{:?}\",\"public_key_present\":{},\"public_key_valid\":{},\"ciphertext_shape\":{},\"unknown_fields\":{}}}",
        o.result,
        o.public_key_present,
        o.public_key_valid,
        o.ciphertext_shape,
        o.unknown_fields
    )
}
fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    let mut args = std::env::args_os().skip(1);
    let mode = args.next();
    let only_arg = args.next().is_none();
    if only_arg && mode.as_deref()==Some(std::ffi::OsStr::new("--authorized-framing-window")) {
        let report=std::panic::catch_unwind(|| {
            let (public,wire)=read_frame(io::stdin().lock())?;
            Some(ns01_offline_p2p::diagnostic_g5::classify_callback(wire,&public))
        }).ok().flatten();
        if let Some(r)=report {
            let _=writeln!(io::stdout().lock(),
                "{{\"stage\":\"{:?}\",\"key_member_present\":{},\"public_key_valid\":{},\"ciphertext_shape\":{},\"unknown_fields\":{},\"prefixed_json_candidate\":{}}}",
                r.stage,r.key_member_present,r.public_key_valid,r.ciphertext_shape,r.unknown_fields,r.prefixed_json_candidate);
        } else {
            let _=writeln!(io::stdout().lock(),"{{\"stage\":\"FrameRejected\",\"key_member_present\":false,\"public_key_valid\":false,\"ciphertext_shape\":false,\"unknown_fields\":false,\"prefixed_json_candidate\":false}}");
        }
        return;
    }
    if only_arg && mode.as_deref()==Some(std::ffi::OsStr::new("--offline-schema-v2")) {
        let r=std::panic::catch_unwind(|| {
            let (public,wire)=read_frame(io::stdin().lock())?;
            Some(ns01_offline_p2p::diagnostic::classify_callback(wire,&public))
        }).ok().flatten();
        if let Some(r)=r {
            let _=writeln!(io::stdout().lock(),
                "{{\"stage\":\"{:?}\",\"key_format\":\"{:?}\",\"key_member_present\":{},\"public_key_valid\":{},\"ciphertext_shape\":{},\"unknown_fields\":{},\"prefixed_json_candidate\":{},\"duplicate_known_field\":{},\"unknown_scalar\":{},\"unknown_container\":{},\"unknown_null\":{}}}",
                r.stage,r.key_format,r.key_member_present,r.public_key_valid,r.ciphertext_shape,r.unknown_fields,r.prefixed_json_candidate,r.duplicate_known_field,r.unknown_scalar,r.unknown_container,r.unknown_null);
        } else {
            let _=writeln!(io::stdout().lock(),"{{\"stage\":\"FrameRejected\"}}");
        }
        return;
    }
    let authorized=only_arg && mode.as_deref()==Some(std::ffi::OsStr::new("--authorized-shape-window"));
    let o = if authorized {
        std::panic::catch_unwind(|| {
            let Some((public,wire))=read_frame(io::stdin().lock()) else { return blocked(Candidate::FormatRejected); };
            ShapeWindow::new(true,public).observe(wire)
        }).unwrap_or_else(|_| blocked(Candidate::FormatRejected))
    } else {
        blocked(Candidate::Unarmed)
    };
    let _ = output(&o);
}
