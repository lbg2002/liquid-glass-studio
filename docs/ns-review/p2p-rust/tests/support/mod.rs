//! Alternate bounded byte carrier for TLS tests in socket-restricted CI.
//! No substitution for actual Unix credentials, TCP binding or FD tests.
#[cfg(not(feature = "memory-loopback"))]
pub type Stream = std::os::unix::net::UnixStream;

#[cfg(not(feature = "memory-loopback"))]
pub fn pair(timeout: std::time::Duration) -> (Stream, Stream) {
    let (a, b) = Stream::pair().unwrap();
    for s in [&a, &b] {
        s.set_read_timeout(Some(timeout)).unwrap();
        s.set_write_timeout(Some(timeout)).unwrap();
    }
    (a, b)
}

#[cfg(feature = "memory-loopback")]
pub use memory::{Stream, pair};

#[cfg(feature = "memory-loopback")]
mod memory {
    use std::{
        io::{self, Cursor, ErrorKind, Read, Write},
        sync::mpsc::{Receiver, RecvTimeoutError, SyncSender, TrySendError, sync_channel},
        time::{Duration, Instant},
    };
    pub struct Stream {
        tx: SyncSender<Vec<u8>>,
        rx: Receiver<Vec<u8>>,
        pending: Cursor<Vec<u8>>,
        timeout: Duration,
    }
    impl std::fmt::Debug for Stream {
        fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            f.write_str("TestStream")
        }
    }
    pub fn pair(timeout: Duration) -> (Stream, Stream) {
        let (a, b) = sync_channel(32);
        let (c, d) = sync_channel(32);
        let end = |tx, rx| Stream {
            tx,
            rx,
            pending: Cursor::default(),
            timeout,
        };
        (end(a, d), end(c, b))
    }
    impl Read for Stream {
        fn read(&mut self, dst: &mut [u8]) -> io::Result<usize> {
            if dst.is_empty() {
                return Ok(0);
            }
            if self.pending.position() as usize == self.pending.get_ref().len() {
                self.pending = match self.rx.recv_timeout(self.timeout) {
                    Ok(bytes) => Cursor::new(bytes),
                    Err(RecvTimeoutError::Timeout) => return Err(ErrorKind::TimedOut.into()),
                    Err(RecvTimeoutError::Disconnected) => return Ok(0),
                }
            }
            self.pending.read(dst)
        }
    }
    impl Write for Stream {
        fn write(&mut self, src: &[u8]) -> io::Result<usize> {
            if src.is_empty() {
                return Ok(0);
            }
            let n = src.len().min(4096);
            let mut chunk = src[..n].to_vec();
            let deadline = Instant::now() + self.timeout;
            loop {
                match self.tx.try_send(chunk) {
                    Ok(()) => return Ok(n),
                    Err(TrySendError::Disconnected(_)) => return Err(ErrorKind::BrokenPipe.into()),
                    Err(TrySendError::Full(data)) => chunk = data,
                }
                if Instant::now() >= deadline {
                    return Err(ErrorKind::TimedOut.into());
                }
                std::thread::sleep(Duration::from_millis(1));
            }
        }
        fn flush(&mut self) -> io::Result<()> {
            Ok(())
        }
    }
}
