//! Explicitly armed private test receiver: never creates network sockets.
//! Parent owns isolated network and hands each connected socket over a private
//! Unix datagram with SCM_RIGHTS. No secrets or peer addresses in output.
use ns01_offline_p2p::{
    native_receive,
    receive_fixture::{Commit, Entry, PrivateRoot},
    session_tls,
};
use std::{
    fs::File,
    io::{self, Read, Write},
    net::{Ipv4Addr, SocketAddrV4, TcpStream},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::net::UnixDatagram,
    },
    sync::atomic::AtomicBool,
    time::{Duration, Instant},
};
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
fn digest(s: &str) -> Option<[u8; 32]> {
    if s.len() != 64 || !s.bytes().all(|b| b.is_ascii_hexdigit()) {
        return None;
    }
    let mut d = [0; 32];
    for i in 0..32 {
        d[i] = u8::from_str_radix(&s[2 * i..2 * i + 2], 16).ok()?
    }
    Some(d)
}
struct DeadlineStream {
    stream: TcpStream,
    end: Instant,
}
impl DeadlineStream {
    fn remaining(&self) -> io::Result<Duration> {
        self.end
            .checked_duration_since(Instant::now())
            .filter(|v| !v.is_zero())
            .map(|v| v.min(Duration::from_secs(3)))
            .ok_or_else(|| io::Error::other("deadline"))
    }
}
impl Read for DeadlineStream {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        self.stream.set_read_timeout(Some(self.remaining()?))?;
        self.stream.read(b)
    }
}
impl Write for DeadlineStream {
    fn write(&mut self, b: &[u8]) -> io::Result<usize> {
        self.stream.set_write_timeout(Some(self.remaining()?))?;
        self.stream.write(b)
    }
    fn flush(&mut self) -> io::Result<()> {
        self.stream.flush()
    }
}
fn request_socket(
    control: &UnixDatagram,
    end: Instant,
    offline_loopback: bool,
) -> Option<(DeadlineStream, SocketAddrV4)> {
    if Instant::now() >= end {
        return None;
    }
    control.send(b"C").ok()?;
    let mut data = [0u8; 7];
    let mut ancillary = [0usize; 8];
    let mut iov = libc::iovec {
        iov_base: data.as_mut_ptr().cast(),
        iov_len: data.len(),
    };
    // SAFETY: initialized buffer pointers live through recvmsg; datagram socket
    // inherited privately from parent. CLOEXEC prevents descendant leakage.
    let mut msg: libc::msghdr = unsafe { std::mem::zeroed() };
    msg.msg_iov = &mut iov;
    msg.msg_iovlen = 1;
    msg.msg_control = ancillary.as_mut_ptr().cast();
    msg.msg_controllen = std::mem::size_of_val(&ancillary);
    let n = unsafe { libc::recvmsg(control.as_raw_fd(), &mut msg, libc::MSG_CMSG_CLOEXEC) };
    if n < 0 {
        return None;
    }
    let mut fds = Vec::new();
    unsafe {
        let mut c = libc::CMSG_FIRSTHDR(&msg);
        while !c.is_null() {
            if (*c).cmsg_level == libc::SOL_SOCKET && (*c).cmsg_type == libc::SCM_RIGHTS {
                let len = (*c).cmsg_len.saturating_sub(libc::CMSG_LEN(0) as usize);
                for i in 0..len / std::mem::size_of::<i32>() {
                    let fd = std::ptr::read_unaligned(libc::CMSG_DATA(c).cast::<i32>().add(i));
                    if fd >= 0 {
                        fds.push(std::os::fd::OwnedFd::from_raw_fd(fd))
                    }
                }
            }
            c = libc::CMSG_NXTHDR(&msg, c);
        }
    }
    if n != 7
        || msg.msg_flags & (libc::MSG_TRUNC | libc::MSG_CTRUNC) != 0
        || data[0] != b'F'
        || fds.len() != 1
    {
        return None;
    }
    let remote = SocketAddrV4::new(
        Ipv4Addr::new(data[1], data[2], data[3], data[4]),
        u16::from_be_bytes([data[5], data[6]]),
    );
    if !(if offline_loopback {
        remote.ip().is_loopback()
    } else {
        remote.ip().is_private() || remote.ip().is_link_local()
    }) || remote.port() == 0
    {
        return None;
    }
    let stream = TcpStream::from(fds.pop()?);
    if stream.peer_addr().ok()? != std::net::SocketAddr::V4(remote) {
        return None;
    }
    // Imported descriptors can carry O_NONBLOCK even if our TcpStream
    // wrapper is new. SO_RCVTIMEO/SO_SNDTIMEO require blocking I/O.
    stream.set_nonblocking(false).ok()?;
    Some((DeadlineStream { stream, end }, remote))
}
fn run() -> Option<()> {
    let args = std::env::args().skip(1).collect::<Vec<_>>();
    if args.len() != 6 {
        return None;
    }
    // Debug-only loopback fixture; never accepts a non-loopback endpoint in
    // this mode and is absent from release behavior.
    let offline_loopback = cfg!(debug_assertions) && args[0] == "--offline-loopback-fixture";
    if args[0] != "--authorized-private-trial" && !offline_loopback {
        return None;
    }
    let fd = args[1].parse::<i32>().ok()?;
    if fd < 3 {
        return None;
    }
    let mut domain = 0i32;
    let mut kind = 0i32;
    let mut len = std::mem::size_of::<i32>() as libc::socklen_t;
    if unsafe {
        libc::getsockopt(
            fd,
            libc::SOL_SOCKET,
            libc::SO_DOMAIN,
            (&mut domain as *mut i32).cast(),
            &mut len,
        )
    } != 0
        || unsafe {
            libc::getsockopt(
                fd,
                libc::SOL_SOCKET,
                libc::SO_TYPE,
                (&mut kind as *mut i32).cast(),
                &mut len,
            )
        } != 0
        || domain != libc::AF_UNIX
        || kind != libc::SOCK_DGRAM
    {
        return None;
    }
    let control = unsafe { UnixDatagram::from_raw_fd(fd) };
    control.peer_addr().ok()?;
    control
        .set_read_timeout(Some(Duration::from_secs(5)))
        .ok()?;
    let expected = Entry {
        name: args[2].clone(),
        size: args[3].parse().ok()?,
        sha256: digest(&args[4])?,
    };
    if expected.size > 4 * 1024 * 1024 {
        return None;
    }
    let root = PrivateRoot::from_handle(File::open(&args[5]).ok()?).ok()?;
    let end = Instant::now() + Duration::from_secs(45);
    let cancel = AtomicBool::new(false);
    let (s, remote) = request_socket(&control, end, offline_loopback).or_else(|| {
        println!("TLS_PROBE_BLOCKED=SocketHandoff");
        None
    })?;
    let leaf = session_tls::observe_reject(s)
        .map_err(|e| println!("TLS_PROBE_BLOCKED={e:?}"))
        .ok()?;
    let fingerprint = hex(&leaf.fingerprint());
    println!("PIN_REQUIRED={fingerprint}");
    io::stdout().flush().ok()?;
    // The controller/user explicitly confirms the presented fingerprint in
    // this one isolated session. EOF, wrong text or expired deadline fails.
    let mut line = String::new();
    io::stdin().read_line(&mut line).ok()?;
    if line.trim() != format!("PIN={fingerprint}") || Instant::now() >= end {
        println!("TLS_PIN_BLOCKED=NotConfirmedOrExpired");
        return None;
    }
    let pin = leaf
        .confirm(true, digest(&fingerprint)?)
        .map_err(|e| println!("TLS_PIN_BLOCKED={e:?}"))
        .ok()?;
    println!("TLS_PIN=confirmed");
    let (s, endpoint) = request_socket(&control, end, offline_loopback).or_else(|| {
        println!("WSS_BLOCKED=SocketHandoff");
        None
    })?;
    if endpoint != remote {
        println!("WSS_BLOCKED=EndpointMismatch");
        return None;
    }
    let pending = native_receive::open(&pin, remote, s, &cancel)
        .map_err(|e| println!("WSS_BLOCKED={e:?}"))
        .ok()?;
    let (name, size) = pending.offered_file();
    if name != expected.name || size != expected.size {
        let _ = pending.reject();
        println!("WSS_BLOCKED=ExpectedFileMismatch");
        return None;
    }
    println!("WSS_FIXTURE_REQUEST=matched");
    let (s, endpoint) = request_socket(&control, end, offline_loopback).or_else(|| {
        println!("HTTPS_BLOCKED=SocketHandoff");
        None
    })?;
    if endpoint != remote {
        println!("HTTPS_BLOCKED=EndpointMismatch");
        return None;
    }
    let result = pending
        .receive_expected(s, root, expected, true, "received", &cancel)
        .map_err(|e| println!("HTTPS_BLOCKED={e:?}"))
        .ok()?;
    if result.commit != Commit::Published {
        println!("LOCAL_PUBLISHED=true durability=unknown sender_notified=false");
        return None;
    }
    println!(
        "LOCAL_PUBLISHED=true sender_notified={}",
        result.sender_notified
    );
    Some(())
}
fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    if run().is_none() {
        println!("TRIAL_BLOCKED");
        std::process::exit(2)
    }
}
