//! Synthetic private D-Bus integration test encoder, never a real I/O entry.
use ns01_offline_p2p::outbound_reference::{GoParameters, OutboundWindow};
use std::io::{Read, Write};
use zeroize::Zeroizing;
fn main() {
    let result = (|| -> Option<()> {
        if std::env::args().collect::<Vec<_>>().get(1..)? != ["--explicit-synthetic-fixture-only"] {
            return None;
        }
        let mut b = Zeroizing::new(Vec::new());
        std::io::stdin().take(4097).read_to_end(&mut b).ok()?;
        let w = OutboundWindow::from_status(b, true, true, true).ok()?;
        let g = GoParameters::new(
            "DIRECT-fixture".into(),
            "synthetic-password".into(),
            "02:11:22:33:44:55".into(),
            32145,
            true,
        )
        .ok()?;
        let data = w.seal(g, "fixture", true, true).ok()?;
        std::io::stdout().write_all(&data).ok()?;
        Some(())
    })();
    if result.is_none() {
        std::process::exit(2)
    }
}
