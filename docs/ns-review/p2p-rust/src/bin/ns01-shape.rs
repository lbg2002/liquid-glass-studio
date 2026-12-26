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
fn read_frame(mut r: impl Read) -> Observation {
    // [u16 BE local PUBLIC DER length][u16 BE request length][public DER][payload]
    let mut header = [0u8; 4];
    if r.read_exact(&mut header).is_err() {
        return blocked(Candidate::FormatRejected);
    }
    let pub_len = u16::from_be_bytes([header[0], header[1]]) as usize;
    let wire_len = u16::from_be_bytes([header[2], header[3]]) as usize;
    if !(1..=128).contains(&pub_len) || !(1..=4096).contains(&wire_len) {
        return blocked(Candidate::FormatRejected);
    }
    let mut public = vec![0u8; pub_len];
    let mut wire = Zeroizing::new(vec![0u8; wire_len]);
    if r.read_exact(&mut public).is_err() || r.read_exact(&mut wire).is_err() {
        return blocked(Candidate::FormatRejected);
    }
    let mut extra = Zeroizing::new([0u8; 1]);
    if !matches!(r.read(&mut *extra), Ok(0)) {
        return blocked(Candidate::FormatRejected);
    }
    ShapeWindow::new(true, public).observe(wire)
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
    let authorized = args
        .next()
        .is_some_and(|v| v == "--authorized-shape-window")
        && args.next().is_none();
    let o = if authorized {
        std::panic::catch_unwind(|| read_frame(io::stdin().lock()))
            .unwrap_or_else(|_| blocked(Candidate::FormatRejected))
    } else {
        blocked(Candidate::Unarmed)
    };
    let _ = output(&o);
}
