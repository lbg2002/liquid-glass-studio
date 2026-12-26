use super::*;
use openssl::{
    hash::MessageDigest,
    ssl::{SslAcceptor, SslFiletype, SslMethod, SslVerifyMode},
};
use socket2::{Domain, SockRef, Socket, Type};
use std::{
    io::Read,
    os::unix::net::UnixDatagram,
    os::fd::{AsRawFd, FromRawFd, OwnedFd},
    net::{Ipv4Addr, SocketAddrV4, TcpListener, UdpSocket},
    sync::atomic::{AtomicUsize, Ordering},
};
use tempfile::NamedTempFile;
pub(super) const PORT: u16 = 53317;
const GROUP: Ipv4Addr = Ipv4Addr::new(224, 0, 0, 167);
const TIMEOUT: Duration = Duration::from_secs(120);
struct Entry {
    name: String,
    size: u64,
    token: String,
    hash: Option<String>,
    busy: bool,
}
pub(super) struct Session {
    peer: String,
    directory: PathBuf,
    saved: Vec<PathBuf>,
    files: HashMap<String, Entry>,
    size: u64,
    done: u64,
    card: V,
    last: Instant,
}
fn label(name: &str) -> String {
    name.chars()
        .filter(|c| {
            !c.is_control() && !matches!(*c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}')
        })
        .take(100)
        .collect()
}
fn filename(raw: &str) -> Result<String> {
    if raw.is_empty()
        || raw.len() > 1024
        || raw.contains('\\')
        || raw
            .split('/')
            .any(|p| p.is_empty() || p == ".." || p == "." || label(p) != p || p.starts_with('.'))
    {
        return Err("unsafe path".into());
    }
    let n = raw.replace('/', "＿");
    if n.len() > 220 {
        return Err("long name".into());
    }
    Ok(n)
}
fn parse_files(v: &V) -> Result<(HashMap<String, Entry>, u64)> {
    let mut files = HashMap::new();
    let mut total = 0u64;
    let obj = v.as_object().ok_or("files")?;
    if obj.is_empty() || obj.len() > 512 {
        return Err("count".into());
    }
    for (id, f) in obj {
        if id.is_empty() || id.len() > 128 || f["id"] != *id {
            return Err("id".into());
        }
        let size = f["size"].as_u64().ok_or("size")?;
        total = total.checked_add(size).ok_or("total")?;
        files.insert(
            id.clone(),
            Entry {
                name: filename(f["fileName"].as_str().ok_or("name")?)?,
                size,
                token: nonce(),
                hash: f["sha256"].as_str().map(str::to_lowercase),
                busy: false,
            },
        );
    }
    Ok((files, total))
}
fn save(tmp: NamedTempFile, dir: &std::path::Path, name: &str) -> Result<PathBuf> {
    let mut tmp = tmp;
    for i in 0..10000 {
        let target = dir.join(if i == 0 {
            name.to_owned()
        } else {
            format!("({i}) {name}")
        });
        match tmp.persist_noclobber(&target) {
            Ok(_) => return Ok(target),
            Err(e) if e.error.kind() == io::ErrorKind::AlreadyExists => tmp = e.file,
            Err(e) => return Err(e.into()),
        }
    }
    Err("too many duplicates".into())
}
pub(super) fn cancel(state: &Shared, id: &str, peer: Option<&str>) -> bool {
    let mut sessions = state.sessions.lock().unwrap();
    if sessions
        .get(id)
        .is_none_or(|s| peer.is_some_and(|p| p != s.peer))
    {
        return false;
    }
    sessions.remove(id);
    state.event(id, json!({"phase":"cancelled","message":"传输已取消"}));
    true
}
// Freeze the local calendar day once per accepted batch, even across midnight.
fn daily_directory(root: &std::path::Path) -> Result<PathBuf> {
    let now: libc::time_t = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)?
        .as_secs()
        .try_into()?;
    let mut local = std::mem::MaybeUninit::<libc::tm>::uninit();
    // SAFETY: localtime_r writes a complete tm into the caller's buffer on success.
    let tm = unsafe {
        if libc::localtime_r(&now, local.as_mut_ptr()).is_null() {
            return Err(io::Error::last_os_error().into());
        }
        local.assume_init()
    };
    Ok(root.canonicalize()?.join(format!(
        "{:04}-{:02}-{:02}",
        tm.tm_year + 1900,
        tm.tm_mon + 1,
        tm.tm_mday
    )))
}

fn save_daily(tmp: NamedTempFile, dir: &std::path::Path, name: &str) -> Result<PathBuf> {
    use std::os::{
        fd::AsRawFd,
        unix::fs::{DirBuilderExt, OpenOptionsExt},
    };
    if let Err(e) = fs::DirBuilder::new().mode(0o700).create(dir) {
        if e.kind() != io::ErrorKind::AlreadyExists {
            return Err(e.into());
        }
    }
    // Pin the destination until the no-clobber rename completes.
    let handle = fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_DIRECTORY)
        .open(dir)?;
    let pinned = PathBuf::from(format!("/proc/self/fd/{}", handle.as_raw_fd()));
    let saved = save(tmp, &pinned, name)?;
    Ok(dir.join(saved.file_name().ok_or("missing filename")?))
}
fn prepare(state: &Shared, peer: &str, body: V) -> Result<(u16, V)> {
    let (files, total) = parse_files(&body["files"])?;
    let dir = PathBuf::from(state.config["directory"].as_str().ok_or("directory")?);
    if !dir.is_absolute() || !dir.is_dir() {
        return Ok((500, json!({})));
    }
    let path = std::ffi::CString::new(dir.as_os_str().as_encoded_bytes())?;
    let mut stats = std::mem::MaybeUninit::uninit();
    // statvfs initializes the buffer only on success.
    let free = unsafe {
        if libc::statvfs(path.as_ptr(), stats.as_mut_ptr()) != 0 {
            return Err(io::Error::last_os_error().into());
        }
        let s = stats.assume_init();
        s.f_bavail.saturating_mul(s.f_frsize)
    };
    if free < total.saturating_add(16 * 1024 * 1024) {
        return Ok((507, json!({})));
    }
    let id = nonce();
    let Ok(rx) = state.reserve(&id) else {
        return Ok((409, json!({})));
    };
    let alias = label(body["info"]["alias"].as_str().unwrap_or("未知设备"));
    let mut card = json!({"phase":"ask","peer":alias,"address":peer.split('|').next(),"current_file":files.values().next().unwrap().name,"file_count":files.len(),"total_bytes":total,"percent":0,"incoming":true});
    state.event(&id, card.clone());
    if rx.recv_timeout(Duration::from_secs(45)).as_deref() != Ok("accept") {
        state.event(
            &id,
            json!({"phase":"rejected","message":"已拒绝或请求超时"}),
        );
        return Ok((403, json!({})));
    }
    let Ok(directory) = daily_directory(&dir) else {
        state.event(&id, json!({"phase":"error","message":"无法访问接收目录"}));
        return Ok((500, json!({})));
    };
    let tokens: HashMap<_, _> = files
        .iter()
        .map(|(k, f)| (k.clone(), f.token.clone()))
        .collect();
    card["phase"] = json!("uploading");
    state.sessions.lock().unwrap().insert(
        id.clone(),
        Session {
            peer: peer.into(),
            directory,
            saved: Vec::new(),
            files,
            size: total,
            done: 0,
            card: card.clone(),
            last: Instant::now(),
        },
    );
    state.event(&id, card);
    let s = state.clone();
    let key = id.clone();
    thread::spawn(move || loop {
        thread::sleep(TIMEOUT);
        let mut map = s.sessions.lock().unwrap();
        let Some(job) = map.get(&key) else { break };
        if job.last.elapsed() >= TIMEOUT {
            map.remove(&key);
            s.event(&key, json!({"phase":"error","message":"接收超时"}));
            break;
        }
    });
    Ok((200, json!({"sessionId":id,"files":tokens})))
}
// The mobile v2 client can stream via HTTP/1.1 Transfer-Encoding: chunked.
// The approved file size is still the upper bound, including zero-byte files.
fn chunk_size(r: &mut impl Read) -> Result<u64> {
    let mut line = [0; 256];
    for i in 0..line.len() {
        r.read_exact(&mut line[i..=i])?;
        if line[i] == b'\n' {
            if let Ok(httparse::Status::Complete((consumed, n))) =
                httparse::parse_chunk_size(&line[..=i])
            {
                if consumed == i + 1 {
                    return Ok(n);
                }
            }
            break;
        }
    }
    Err("invalid chunk size".into())
}

fn crlf(r: &mut impl Read) -> Result<()> {
    let mut pair = [0; 2];
    r.read_exact(&mut pair)?;
    if pair != *b"\r\n" {
        return Err("invalid chunk boundary".into());
    }
    Ok(())
}
fn upload(
    state: &Shared,
    peer: &str,
    q: &HashMap<String, String>,
    length: Option<u64>,
    r: &mut impl Read,
) -> Result<(u16, V)> {
    let id = q.get("sessionId").ok_or("session")?;
    let fid = q.get("fileId").ok_or("file")?;
    let (name, hash, n) = {
        let mut map = state.sessions.lock().unwrap();
        let s = map.get_mut(id).ok_or("expired")?;
        let f = s.files.get_mut(fid).ok_or("file")?;
        if peer != s.peer
            || q.get("token") != Some(&f.token)
            || length.is_some_and(|n| n != f.size)
            || f.busy
        {
            return Ok((403, json!({})));
        }
        f.busy = true;
        (f.name.clone(), f.hash.clone(), f.size)
    };
    let result = (|| -> Result<()> {
        let dir = PathBuf::from(state.config["directory"].as_str().ok_or("dir")?);
        let mut tmp = NamedTempFile::new_in(&dir)?;
        let mut buf = [0; 65536];
        let mut left = n;
        let mut remaining_chunk = length.unwrap_or(0);
        let mut digest = openssl::sha::Sha256::new();
        let mut tick = Instant::now();
        while left > 0 {
            if remaining_chunk == 0 {
                remaining_chunk = chunk_size(r)?;
                if remaining_chunk == 0 || remaining_chunk > left {
                    return Err("unexpected chunk length".into());
                }
            }
            let len = remaining_chunk.min(buf.len() as u64) as usize;
            let count = r.read(&mut buf[..len])?;
            if count == 0 {
                return Err("truncated".into());
            }
            tmp.write_all(&buf[..count])?;
            if hash.is_some() {
                digest.update(&buf[..count]);
            }
            left -= count as u64;
            remaining_chunk -= count as u64;
            if length.is_none() && remaining_chunk == 0 {
                crlf(r)?;
            }
            let mut map = state.sessions.lock().unwrap();
            let s = map.get_mut(id).ok_or("cancelled")?;
            s.last = Instant::now();
            s.done += count as u64;
            if tick.elapsed() >= Duration::from_millis(200) {
                tick = Instant::now();
                s.card["current_file"] = json!(name);
                s.card["percent"] = json!((s.done as f64 * 100. / s.size.max(1) as f64).min(99.9));
                state.event(id, s.card.clone());
            }
        }
        if length.is_none() {
            if chunk_size(r)? != 0 {
                return Err("excess payload".into());
            }
            crlf(r)?;
        }
        if hash.is_some_and(|h| {
            h != digest
                .finish()
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>()
        }) {
            return Err("checksum".into());
        }
        tmp.as_file().sync_all()?;
        let mut map = state.sessions.lock().unwrap();
        let s = map.get_mut(id).ok_or("cancelled")?;
        let file = save_daily(tmp, &s.directory, &name)?;
        {
            let mut queue = state.received.lock().unwrap();
            if queue.len() >= 30 {
                queue.pop_front();
            }
            queue.push_back(file.to_string_lossy().into_owned());
        }
        state.signal("Received", &json!({}));
        s.saved.push(file);
        s.files.remove(fid);
        if s.files.is_empty() {
            let mut v = s.card.clone();
            v["current_file"] = json!(s
                .saved
                .last()
                .and_then(|p| p.file_name())
                .and_then(|x| x.to_str()));
            v["day"] = json!(s.directory.file_name().and_then(|x| x.to_str()));
            let target = std::mem::take(&mut s.saved);
            state
                .destinations
                .lock()
                .unwrap()
                .insert(id.clone(), target);
            map.remove(id);
            v["phase"] = json!("done");
            v["percent"] = json!(100);
            v["message"] = json!("接收完成");
            state.event(id, v);
        }
        Ok(())
    })();
    if let Err(e) = result {
        if state.sessions.lock().unwrap().remove(id).is_some() {
            state.event(
                id,
                json!({"phase":"error","message":"接收失败，请检查连接和磁盘空间"}),
            );
        }
        return Ok((
            if e.to_string() == "checksum" {
                422
            } else {
                500
            },
            json!({}),
        ));
    }
    Ok((200, json!({})))
}
fn handle(
    state: &Shared,
    peer: &str,
    stream: &mut (impl Read + Write),
    info: &V,
) -> Result<(u16, V)> {
    let mut reader = BufReader::new(stream);
    let mut bytes = Vec::new();
    while !bytes.ends_with(b"\r\n\r\n") {
        if bytes.len() >= 16384 {
            return Err("headers".into());
        }
        let mut b = [0];
        reader.read_exact(&mut b)?;
        bytes.push(b[0]);
    }
    let mut headers = [httparse::EMPTY_HEADER; 64];
    let mut req = httparse::Request::new(&mut headers);
    if !req.parse(&bytes)?.is_complete() {
        return Err("headers".into());
    }
    let mut len = None;
    let mut chunked = false;
    for h in req.headers.iter() {
        if h.name.eq_ignore_ascii_case("transfer-encoding") {
            if chunked || !h.value.eq_ignore_ascii_case(b"chunked") {
                return Err("unsupported encoding".into());
            }
            chunked = true;
        }
        if h.name.eq_ignore_ascii_case("content-length") {
            if len.is_some() {
                return Err("ambiguous length".into());
            }
            len = Some(std::str::from_utf8(h.value)?.parse::<u64>()?);
        }
    }
    if chunked && len.is_some() {
        return Err("ambiguous length".into());
    }
    let path = req
        .path
        .ok_or("path")?
        .strip_prefix("/api/localsend/v2/")
        .ok_or("version")?;
    let (route, query) = path.split_once('?').unwrap_or((path, ""));
    let q = url::form_urlencoded::parse(query.as_bytes())
        .into_owned()
        .collect();
    match (req.method, route) {
        (Some("GET"), "info") => Ok((200, info.clone())),
        (Some("POST"), "register") => {
            if let Some(n) = len {
                if n > 8192 || chunked {
                    return Err("register size".into());
                }
                let mut b = vec![0; n as usize];
                reader.read_exact(&mut b)?;
                if let Ok(v) = serde_json::from_slice::<V>(&b) {
                    if let Some((ip, _)) = peer.split_once('|') {
                        record_peer(state, v, ip);
                    }
                }
            }
            Ok((200, info.clone()))
        }
        (Some("POST"), "prepare-upload") => {
            let n = len.ok_or("length")?;
            if n > 1048576 {
                return Err("too large".into());
            }
            let mut b = vec![0; n as usize];
            reader.read_exact(&mut b)?;
            prepare(state, peer, serde_json::from_slice(&b)?)
        }
        (Some("POST"), "upload") if chunked || len.is_some() => {
            upload(state, peer, &q, len, &mut reader)
        }
        (Some("POST"), "cancel") => Ok((
            if cancel(state, q.get("sessionId").ok_or("session")?, Some(peer)) {
                200
            } else {
                403
            },
            json!({}),
        )),
        _ => Ok((404, json!({}))),
    }
}
#[derive(Default)]
pub(super) struct Health {
    pub(super) tcp: bool,
    pub(super) udp: bool,
    pub(super) error: String,
    tcp_error: String,
    udp_error: String,
}
impl Health {
    pub(super) fn status(&self, mode: &str) -> String {
        if mode != "smart" {
            return if mode == "eco" { "按需发送" } else { "已关闭" }.into();
        }
        match (self.tcp, self.udp) {
            (true, true) => "正在监听".into(),
            (true, false) => "可通过 IP 接收，自动发现不可用".into(),
            _ if self.error.is_empty() => "正在启动".into(),
            _ => format!("接收不可用 · {}", self.error),
        }
    }
}

#[derive(Default)]
pub(super) struct Discovery {
    socket: Option<Arc<UdpSocket>>,
    wake: Option<UnixDatagram>,
    interfaces: Vec<Ipv4Addr>,
    last_request: Option<Instant>,
    until: Option<Instant>,
    devices: HashMap<String, V>,
}
fn info(state: &Shared, announce: bool) -> V {
    json!({"alias":state.config["alias"],"version":"2.1","deviceType":"desktop",
        "deviceModel":"Linux","fingerprint":state.config["fingerprint"],"port":PORT,
        "protocol":"https","download":false,"announce":announce})
}
fn health(state: &Shared, tcp: bool, ready: bool, error: &str) {
    let (status, both, changed) = {
        let mut h = state.health.lock().unwrap();
        let old = (h.tcp, h.udp, h.error.clone());
        if tcp {
            h.tcp = ready;
            h.tcp_error = error.into();
        } else {
            h.udp = ready;
            h.udp_error = error.into();
        }
        h.error = if h.tcp_error.is_empty() { h.udp_error.clone() } else { h.tcp_error.clone() };
        (h.status("smart"), h.tcp && h.udp, old != (h.tcp, h.udp, h.error.clone()))
    };
    if changed { state.signal("Status", &json!(status)); }
    if both {
        announce(state, true);
    }
}
fn announce(state: &Shared, is_announcement: bool) -> bool {
    advertise(state, is_announcement, None)
}
fn reply_peer(ip: Ipv4Addr) -> Option<Ipv4Addr> {
    // Never use an address or port supplied in the JSON payload.
    (ip.is_private() || ip.is_link_local()).then_some(ip)
}
fn advertise(state: &Shared, is_announcement: bool, peer: Option<Ipv4Addr>) -> bool {
    // Hold health through the send: a failed listener may not advertise itself.
    let h = state.health.lock().unwrap();
    if !h.tcp || !h.udp {
        return false;
    }
    let d = state.discovery.lock().unwrap();
    let Some(sock) = d.socket.as_ref() else { return false };
    let socket = SockRef::from(sock.as_ref());
    let body = info(state, is_announcement).to_string();
    // Some Wi-Fi access points suppress multicast on the return path. Keep
    // the normal multicast response and also reply directly to the LAN sender.
    let mut sent = peer.is_some_and(|ip| sock.send_to(body.as_bytes(), (ip, PORT)).is_ok());
    for ip in &d.interfaces {
        if socket.set_multicast_if_v4(ip).is_ok() {
            sent |= sock.send_to(body.as_bytes(), (GROUP, PORT)).is_ok();
        }
    }
    sent
}
pub(super) fn discover(state: &Shared) -> bool {
    if state.config["mode"] != "smart" {
        return false;
    }
    let (cached, throttled) = {
        let mut d = state.discovery.lock().unwrap();
        // Concurrent scans share the same socket and window.
        let now = Instant::now();
        if !d.until.is_some_and(|until| until > now) {
            d.devices.clear();
        }
        d.until = Some(now + Duration::from_secs(6));
        let throttled = d.last_request.is_some_and(|last| last.elapsed() < Duration::from_millis(500));
        if !throttled { d.last_request = Some(now); }
        (d.devices.values().cloned().collect::<Vec<_>>(), throttled)
    };
    for value in cached { state.signal("Device", &value); }
    if throttled {
        let h = state.health.lock().unwrap();
        return h.tcp && h.udp;
    }
    announce(state, true)
}
fn record_peer(state: &Shared, mut value: V, ip: &str) {
    let Some(fp) = value["fingerprint"].as_str() else { return };
    if fp.is_empty() || fp.len() > 128 || fp.eq_ignore_ascii_case(state.config["fingerprint"].as_str().unwrap_or(""))
        || ip.parse::<Ipv4Addr>().is_err() {
        return;
    }
    let key = fp.to_ascii_lowercase().replace(':', "");
    value["ip"] = json!(ip);
    let mut d = state.discovery.lock().unwrap();
    if !d.until.is_some_and(|until| until > Instant::now()) {
        return;
    }
    if d.devices.get(&key) == Some(&value) || (d.devices.len() >= 128 && !d.devices.contains_key(&key)) {
        return;
    }
    d.devices.insert(key, value.clone());
    drop(d);
    state.signal("Device", &value);
}
fn error_category(e: &std::io::Error, fallback: &'static str) -> &'static str {
    match e.kind() {
        std::io::ErrorKind::AddrInUse => "port_in_use",
        std::io::ErrorKind::AddrNotAvailable => "no_interface",
        std::io::ErrorKind::PermissionDenied => "permission_denied",
        _ => fallback,
    }
}
fn retry_delay(delay: &mut u64) {
    thread::sleep(Duration::from_secs(*delay));
    *delay = (*delay * 2).min(30);
}
fn tls_acceptor(state: &Shared) -> Result<SslAcceptor> {
    let mut tls = SslAcceptor::mozilla_intermediate_v5(SslMethod::tls())?;
    tls.set_certificate_file(state.config["cert"].as_str().ok_or("cert")?, SslFiletype::PEM)?;
    tls.set_private_key_file(state.config["key"].as_str().ok_or("key")?, SslFiletype::PEM)?;
    tls.check_private_key()?;
    // LocalSend uses self-signed identities. Bind uploads to certificate and address.
    tls.set_verify_callback(SslVerifyMode::PEER, |_, _| true);
    Ok(tls.build())
}
fn tcp_loop(state: Shared) {
    let active = Arc::new(AtomicUsize::new(0));
    let mut delay = 1;
    loop {
        let tls = match tls_acceptor(&state) {
            Ok(tls) => Arc::new(tls),
            Err(_) => {
                health(&state, true, false, "certificate");
                retry_delay(&mut delay);
                continue;
            }
        };
        let tcp = match TcpListener::bind((Ipv4Addr::UNSPECIFIED, PORT)) {
            Ok(tcp) => tcp,
            Err(e) => {
                health(&state, true, false, error_category(&e, "tcp_bind"));
                retry_delay(&mut delay);
                continue;
            }
        };
        health(&state, true, true, "");
        delay = 1;
        loop {
            let (sock, addr) = match tcp.accept() {
                Ok(pair) => pair,
                Err(e) if matches!(e.kind(), std::io::ErrorKind::Interrupted | std::io::ErrorKind::ConnectionAborted) => continue,
                Err(e) => {
                    health(&state, true, false, error_category(&e, "tcp_accept"));
                    break;
                }
            };
            if active.load(Ordering::Relaxed) >= 16 {
                continue;
            }
            let _ = sock.set_read_timeout(Some(Duration::from_secs(20)));
            let _ = sock.set_write_timeout(Some(Duration::from_secs(10)));
            let tls = tls.clone();
            let state = state.clone();
            let active = active.clone();
            active.fetch_add(1, Ordering::Relaxed);
            thread::spawn(move || {
                if let Ok(mut stream) = tls.accept(sock) {
                    let fp = stream.ssl().peer_certificate()
                        .and_then(|c| c.digest(MessageDigest::sha256()).ok())
                        .map(|d| d.iter().map(|x| format!("{x:02x}")).collect::<String>())
                        .unwrap_or_default();
                    let peer = format!("{}|{}", addr.ip(), fp);
                    let (status, v) = handle(&state, &peer, &mut stream, &info(&state, false))
                        .unwrap_or((400, json!({})));
                    let body = v.to_string();
                    let _ = write!(stream,"HTTP/1.1 {status} Result\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {}\r\n\r\n{body}",body.len());
                    let _ = stream.shutdown();
                }
                active.fetch_sub(1, Ordering::Relaxed);
            });
        }
        drop(tcp);
        retry_delay(&mut delay);
    }
}
fn lan_interfaces() -> std::io::Result<Vec<Ipv4Addr>> {
    // getifaddrs is a one-shot snapshot, invoked on startup and route events only.
    let mut head: *mut libc::ifaddrs = std::ptr::null_mut();
    if unsafe { libc::getifaddrs(&mut head) } != 0 {
        return Err(std::io::Error::last_os_error());
    }
    struct Guard(*mut libc::ifaddrs);
    impl Drop for Guard {
        fn drop(&mut self) { unsafe { libc::freeifaddrs(self.0) } }
    }
    let _guard = Guard(head);
    let mut addresses = Vec::new();
    let mut cursor = head;
    let excluded = ["lo", "docker", "br-", "veth", "virbr", "flclash", "clash",
        "tun", "utun", "tap", "tailscale", "wg", "zt", "mihomo"];
    while !cursor.is_null() {
        let iface = unsafe { &*cursor };
        cursor = iface.ifa_next;
        if iface.ifa_addr.is_null() || iface.ifa_name.is_null()
            || unsafe { (*iface.ifa_addr).sa_family as i32 } != libc::AF_INET
            || iface.ifa_flags & libc::IFF_UP as u32 == 0
            || iface.ifa_flags & libc::IFF_MULTICAST as u32 == 0
            || iface.ifa_flags & libc::IFF_LOOPBACK as u32 != 0 {
            continue;
        }
        let name = unsafe { std::ffi::CStr::from_ptr(iface.ifa_name) }.to_string_lossy().to_ascii_lowercase();
        if excluded.iter().any(|prefix| name.starts_with(*prefix)) { continue; }
        let addr = unsafe { &*(iface.ifa_addr as *const libc::sockaddr_in) };
        let ip = Ipv4Addr::from(addr.sin_addr.s_addr.to_ne_bytes());
        if !ip.is_unspecified() && !ip.is_loopback() && !ip.is_multicast() && !addresses.contains(&ip) {
            addresses.push(ip);
        }
    }
    addresses.sort();
    Ok(addresses)
}
fn route_socket() -> std::io::Result<OwnedFd> {
    let fd = unsafe { libc::socket(libc::AF_NETLINK, libc::SOCK_RAW | libc::SOCK_CLOEXEC | libc::SOCK_NONBLOCK, libc::NETLINK_ROUTE) };
    if fd < 0 { return Err(std::io::Error::last_os_error()); }
    let fd = unsafe { OwnedFd::from_raw_fd(fd) };
    let mut addr: libc::sockaddr_nl = unsafe { std::mem::zeroed() };
    addr.nl_family = libc::AF_NETLINK as libc::sa_family_t;
    // RTMGRP_LINK | RTMGRP_IPV4_IFADDR | RTMGRP_IPV4_ROUTE
    addr.nl_groups = 1 | 0x10 | 0x40;
    let rc = unsafe { libc::bind(fd.as_raw_fd(), &addr as *const _ as *const libc::sockaddr,
        std::mem::size_of_val(&addr) as libc::socklen_t) };
    if rc < 0 { return Err(std::io::Error::last_os_error()); }
    Ok(fd)
}
fn udp_socket() -> std::io::Result<UdpSocket> {
    let udp = Socket::new(Domain::IPV4, Type::DGRAM, None)?;
    udp.set_reuse_address(true)?;
    udp.bind(&SocketAddrV4::new(Ipv4Addr::UNSPECIFIED, PORT).into())?;
    let udp = UdpSocket::from(udp);
    udp.set_multicast_ttl_v4(1)?;
    udp.set_multicast_loop_v4(true)?;
    Ok(udp)
}
fn refresh_interfaces(state: &Shared, udp: &UdpSocket) -> std::io::Result<()> {
    let wanted = lan_interfaces()?;
    let mut d = state.discovery.lock().unwrap();
    // A new Wi-Fi link may reuse the same IPv4 address and a different ifindex.
    for ip in d.interfaces.drain(..) {
        let _ = udp.leave_multicast_v4(&GROUP, &ip);
    }
    for ip in wanted {
        if udp.join_multicast_v4(&GROUP, &ip).is_ok() {
            d.interfaces.push(ip);
        }
    }
    d.devices.clear();
    d.last_request = None;
    let ready = !d.interfaces.is_empty();
    drop(d);
    health(state, false, ready, if ready { "" } else { "no_interface" });
    Ok(())
}
fn drain_routes(fd: &OwnedFd) -> std::io::Result<()> {
    let mut buf = [0u8; 16384];
    // Bound event coalescing: after a burst re-read current interfaces, not individual messages.
    for _ in 0..64 {
        let n = unsafe { libc::recv(fd.as_raw_fd(), buf.as_mut_ptr().cast(), buf.len(), 0) };
        if n == 0 { return Err(std::io::ErrorKind::UnexpectedEof.into()); }
        if n < 0 {
            let err = std::io::Error::last_os_error();
            if err.kind() == std::io::ErrorKind::WouldBlock || err.raw_os_error() == Some(libc::ENOBUFS) { break; }
            if err.kind() == std::io::ErrorKind::Interrupted { continue; }
            return Err(err);
        }
    }
    Ok(())
}
#[derive(Default)]
struct ReplyLimiter {
    peers: HashMap<Ipv4Addr, Instant>,
    window: Option<Instant>,
    count: usize,
}
impl ReplyLimiter {
    fn allow(&mut self, ip: Ipv4Addr) -> bool {
        let now = Instant::now();
        if !self.window.is_some_and(|w| w.elapsed() < Duration::from_secs(1)) {
            self.window = Some(now);
            self.count = 0;
        }
        self.peers.retain(|_, t| t.elapsed() < Duration::from_millis(500));
        if self.count >= 16 || self.peers.contains_key(&ip) { return false; }
        self.count += 1;
        self.peers.insert(ip, now);
        true
    }
}
// The existing UDP thread owns all multicast changes, including wake from sleep.
pub(super) fn resume(state: &Shared) -> bool {
    let d = state.discovery.lock().unwrap();
    d.wake.as_ref().is_some_and(|tx| tx.send(&[1]).is_ok())
}
fn udp_events(state: &Shared, udp: &UdpSocket, route: &OwnedFd) -> std::io::Result<()> {
    let (rx, tx) = UnixDatagram::pair()?;
    tx.set_nonblocking(true)?;
    rx.set_nonblocking(true)?;
    state.discovery.lock().unwrap().wake = Some(tx);
    refresh_interfaces(state, udp)?;
    let mut refresh_at: Option<Instant> = None;
    let mut buf = [0; 8192];
    let mut limiter = ReplyLimiter::default();
    let mut pollfds = [
        libc::pollfd { fd: udp.as_raw_fd(), events: libc::POLLIN, revents: 0 },
        libc::pollfd { fd: route.as_raw_fd(), events: libc::POLLIN, revents: 0 },
        libc::pollfd { fd: rx.as_raw_fd(), events: libc::POLLIN, revents: 0 },
    ];
    loop {
        // No idle polling timer: wait for LAN datagrams or kernel network events.
        let timeout = refresh_at.map_or(-1, |at| {
            let remaining = at.saturating_duration_since(Instant::now());
            if remaining.is_zero() { 0 } else { remaining.as_millis().max(1) as i32 }
        });
        let rc = unsafe { libc::poll(pollfds.as_mut_ptr(), pollfds.len() as libc::nfds_t, timeout) };
        if rc < 0 {
            let err = std::io::Error::last_os_error();
            if err.kind() == std::io::ErrorKind::Interrupted { continue; }
            return Err(err);
        }
        if pollfds[1].revents & (libc::POLLIN | libc::POLLERR) != 0 {
            drain_routes(route)?;
            refresh_at.get_or_insert_with(|| Instant::now() + Duration::from_millis(300));
        }
        if pollfds[2].revents & libc::POLLIN != 0 {
            for _ in 0..64 {
                if rx.recv(&mut [0; 1]).is_err() { break; }
            }
            refresh_at.get_or_insert_with(|| Instant::now() + Duration::from_millis(300));
        }
        if refresh_at.is_some_and(|at| Instant::now() >= at) {
            refresh_at = None;
            refresh_interfaces(state, udp)?;
            state.signal("NetworkReset", &json!({}));
        }
        if pollfds.iter().any(|p| p.revents & (libc::POLLHUP | libc::POLLNVAL) != 0)
            || pollfds[0].revents & libc::POLLERR != 0 {
            return Err(std::io::ErrorKind::BrokenPipe.into());
        }
        if pollfds[0].revents & libc::POLLIN == 0 { continue; }
        let (n, addr) = match udp.recv_from(&mut buf) {
            Ok(pair) => pair,
            Err(e) if e.kind() == std::io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e),
        };
        let std::net::IpAddr::V4(ip) = addr.ip() else { continue };
        if let Ok(v) = serde_json::from_slice::<V>(&buf[..n]) {
            if v["fingerprint"].is_string() && v["fingerprint"] != state.config["fingerprint"] {
                let reply = v["announce"] == true;
                record_peer(state, v, &ip.to_string());
                if reply && limiter.allow(ip) {
                    advertise(state, false, reply_peer(ip));
                }
            }
        }
    }
}
fn udp_loop(state: Shared) {
    let mut delay = 1;
    loop {
        let udp = match udp_socket() {
            Ok(udp) => Arc::new(udp),
            Err(e) => {
                health(&state, false, false, error_category(&e, "udp_bind"));
                retry_delay(&mut delay);
                continue;
            }
        };
        let route = match route_socket() {
            Ok(route) => route,
            Err(e) => {
                health(&state, false, false, error_category(&e, "route_socket"));
                retry_delay(&mut delay);
                continue;
            }
        };
        state.discovery.lock().unwrap().socket = Some(udp.clone());
        let started = Instant::now();
        let result = udp_events(&state, &udp, &route);
        health(&state, false, false, result.as_ref().err().map(|e| error_category(e, "udp_receive")).unwrap_or("udp_receive"));
        {
            let mut d = state.discovery.lock().unwrap();
            d.wake = None;
            d.socket = None;
            d.interfaces.clear();
            d.devices.clear();
            d.until = None;
        }
        state.signal("NetworkReset", &json!({}));
        drop(udp);
        drop(route);
        if started.elapsed() > Duration::from_secs(30) { delay = 1; }
        retry_delay(&mut delay);
    }
}
pub(super) fn listen(state: Shared) {
    let tcp_state = state.clone();
    thread::spawn(move || tcp_loop(tcp_state));
    thread::spawn(move || udp_loop(state));
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;
    fn setup() -> (tempfile::TempDir, Shared) {
        let t = tempfile::tempdir().unwrap();
        let state = Arc::new(State {
            base: t.path().into(),
            config: json!({"directory":t.path()}),
            bus: OnceLock::new(),
            destinations: Default::default(),
            received: Default::default(),
            cards: Default::default(),
            sessions: Default::default(),
            replies: Default::default(),
            idle: Mutex::new(Instant::now()),
            discovery: Default::default(),
            health: Default::default(),
        });
        (t, state)
    }
    fn offer(s: &Shared, reply: &'static str) -> (u16, V) {
        let receiver = s.clone();
        let handle = thread::spawn(move || {
            let body=json!({"info":{"alias":"Phone"},"files":{"f":{"fileName":"文件.txt","id":"f","size":3}}}).to_string();
            let mut stream=Cursor::new(format!("POST /api/localsend/v2/prepare-upload HTTP/1.1\r\nContent-Length: {}\r\n\r\n{body}",body.len()).into_bytes());
            handle(&receiver, "peer", &mut stream, &V::Null).unwrap()
        });
        for _ in 0..200 {
            let id = s
                .cards
                .lock()
                .unwrap()
                .iter()
                .find(|(_, v)| v["phase"] == "ask")
                .map(|(k, _)| k.clone());
            if let Some(id) = id {
                assert!(Service(s.clone()).respond(&id, reply));
                return handle.join().unwrap();
            }
            thread::sleep(Duration::from_millis(5));
        }
        panic!("no offer")
    }
    fn post(s: &Shared, v: &V, peer: &str, body: &str) -> Result<(u16, V)> {
        let mut request=Cursor::new(format!("POST /api/localsend/v2/upload?sessionId={}&fileId=f&token={} HTTP/1.1\r\nContent-Length: 3\r\n\r\n{body}",v["sessionId"].as_str().unwrap(),v["files"]["f"].as_str().unwrap()).into_bytes());
        handle(s, peer, &mut request, &V::Null)
    }
    #[test]
    fn discovery_replies_are_local_rate_limited_and_require_both_listeners() {
        let ip = Ipv4Addr::new(192, 168, 1, 28);
        assert_eq!(reply_peer(ip), Some(ip));
        assert!(reply_peer(Ipv4Addr::LOCALHOST).is_none());
        assert!(reply_peer(GROUP).is_none());
        assert!(reply_peer(Ipv4Addr::new(203, 0, 113, 4)).is_none());
        let mut limiter = ReplyLimiter::default();
        assert!(limiter.allow(ip));
        assert!(!limiter.allow(ip));
        let (_tmp, state) = setup();
        assert!(!advertise(&state, false, Some(ip)));
        state.health.lock().unwrap().tcp = true;
        assert!(!advertise(&state, false, Some(ip)));
    }
    #[test]
    fn paths_and_sizes() {
        for name in [
            "",
            "/etc/passwd",
            "../file",
            "a/../../x",
            "a\\b",
            ".config",
            "x\u{202e}jpg",
        ] {
            assert!(filename(name).is_err())
        }
        assert_eq!(filename("目录/a.txt").unwrap(), "目录＿a.txt");
        assert!(parse_files(&json!({"a":{"id":"a","size":-1,"fileName":"x"}})).is_err());
        assert!(parse_files(&json!({"a":{"id":"a","size":u64::MAX,"fileName":"x"},"b":{"id":"b","size":1,"fileName":"y"}})).is_err());
    }
    #[test]
    fn confirm_upload_no_overwrite_or_replay() {
        let (t, s) = setup();
        let day = daily_directory(t.path()).unwrap();
        fs::create_dir(&day).unwrap();
        fs::write(day.join("文件.txt"), "old").unwrap();
        let (code, v) = offer(&s, "accept");
        assert_eq!(code, 200);
        assert_eq!(post(&s, &v, "different", "abc").unwrap().0, 403);
        let mut wrong = v.clone();
        wrong["files"]["f"] = json!("wrong");
        assert_eq!(post(&s, &wrong, "peer", "abc").unwrap().0, 403);
        assert_eq!(post(&s, &v, "peer", "abc").unwrap().0, 200);
        assert!(post(&s, &v, "peer", "abc").is_err());
        let id = v["sessionId"].as_str().unwrap();
        assert_eq!(
            s.destination(id, "open"),
            Some(vec![day.join("(1) 文件.txt")])
        );
        assert_eq!(s.destination(id, "open-folder"), Some(vec![day.clone()]));
        assert_eq!(
            Service(s.clone()).take_received(),
            vec![day.join("(1) 文件.txt").to_str().unwrap()]
        );
        assert!(Service(s.clone()).take_received().is_empty());
        assert_eq!(fs::read(day.join("文件.txt")).unwrap(), b"old");
        assert_eq!(fs::read(day.join("(1) 文件.txt")).unwrap(), b"abc");
    }
    #[test]
    fn reject_cancel_and_truncation() {
        let (t, s) = setup();
        assert_eq!(offer(&s, "reject").0, 403);
        let (_, v) = offer(&s, "accept");
        let id = v["sessionId"].as_str().unwrap();
        assert!(!cancel(&s, id, Some("wrong")));
        assert!(cancel(&s, id, None));
        assert!(post(&s, &v, "peer", "abc").is_err());
        let (_, v) = offer(&s, "accept");
        assert_eq!(post(&s, &v, "peer", "a").unwrap().0, 500);
        assert_eq!(fs::read_dir(t.path()).unwrap().count(), 0);
        assert!(s.replies.lock().unwrap().is_empty());
    }
    #[test]
    fn chunked_upload_requires_exact_size_and_terminator() {
        let (dir, s) = setup();
        for (body, ok) in [
            ("3\r\nabc\r\n", false),
            ("4\r\nabcd\r\n0\r\n\r\n", false),
            ("1\r\na\r\n0\r\n\r\n", false),
            ("1\r\na\r\n2\r\nbc\r\n0\r\n\r\n", true),
        ] {
            let (_, v) = offer(&s, "accept");
            let mut r=Cursor::new(format!("POST /api/localsend/v2/upload?sessionId={}&fileId=f&token={} HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n{body}",v["sessionId"].as_str().unwrap(),v["files"]["f"].as_str().unwrap()).into_bytes());
            assert_eq!(handle(&s, "peer", &mut r, &V::Null).unwrap().0 == 200, ok);
            assert_eq!(
                daily_directory(dir.path())
                    .unwrap()
                    .join("文件.txt")
                    .exists(),
                ok
            );
        }
        let mut r=Cursor::new(b"POST /api/localsend/v2/upload HTTP/1.1\r\nTransfer-Encoding: chunked\r\nContent-Length: 3\r\n\r\n".to_vec());
        assert!(handle(&s, "peer", &mut r, &V::Null).is_err());
    }
    #[test]
    fn daily_folder_is_pinned_and_not_a_symlink() {
        let (t, s) = setup();
        let outside = tempfile::tempdir().unwrap();
        let day = daily_directory(t.path()).unwrap();
        assert_eq!(day.file_name().unwrap().len(), 10);
        std::os::unix::fs::symlink(outside.path(), &day).unwrap();
        let (_, v) = offer(&s, "accept");
        assert_eq!(post(&s, &v, "peer", "abc").unwrap().0, 500);
        assert_eq!(fs::read_dir(outside.path()).unwrap().count(), 0);
        assert!(s.destinations.lock().unwrap().is_empty());
    }
    #[test]
    fn batch_offers_only_received_files_and_original_directory() {
        let (t, s) = setup();
        let (_, v) = offer(&s, "accept");
        let id = v["sessionId"].as_str().unwrap();
        let day = t.path().join("2025-12-31");
        // Model a batch accepted before midnight. No upload may recompute its day.
        {
            let mut sessions = s.sessions.lock().unwrap();
            let job = sessions.get_mut(id).unwrap();
            job.directory = day.clone();
            job.card["file_count"] = json!(2);
            job.files.insert(
                "g".into(),
                Entry {
                    name: "next.txt".into(),
                    size: 0,
                    token: "two".into(),
                    hash: None,
                    busy: false,
                },
            );
        }
        assert_eq!(post(&s, &v, "peer", "abc").unwrap().0, 200);
        assert!(s.destination(id, "open-folder").is_none());
        let query = HashMap::from([
            ("sessionId".into(), id.into()),
            ("fileId".into(), "g".into()),
            ("token".into(), "two".into()),
        ]);
        assert_eq!(
            upload(&s, "peer", &query, Some(0), &mut io::empty())
                .unwrap()
                .0,
            200
        );
        fs::write(day.join("unrelated.txt"), "other").unwrap();
        assert_eq!(s.destination(id, "open-folder"), Some(vec![day.clone()]));
        assert_eq!(
            s.destination(id, "open"),
            Some(vec![day.join("文件.txt"), day.join("next.txt")])
        );
        assert!(s.destination(id, "unrecognized").is_none());
    }
}
