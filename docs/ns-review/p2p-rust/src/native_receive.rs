//! First runnable MTA reference data-plane for a *single pre-known test file*.
//! Independent explicit session pin, manual user approval, exact local expected
//! SHA-256. No BLE/phone identity claim, no connection establishment, no live CLI.
//! Public wire reference: cattysend c0b2c757/transfer/{protocol,receiver_client}.rs.
use crate::{
    receive_fixture::{self, Commit, Entry, PrivateRoot, Receiver},
    session_tls::SessionPin,
};
use openssl::ssl::SslStream;
use serde::Deserialize;
use std::{
    io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write},
    net::SocketAddrV4,
    sync::atomic::{AtomicBool, Ordering},
};
use tungstenite::{Message, WebSocket, client::client_with_config, protocol::WebSocketConfig};
use zeroize::Zeroizing;

const MAX_WIRE: usize = 16384;
const MAX_TRIAL_FILE: u64 = 4 * 1024 * 1024;
const MAX_ARCHIVE: u64 = 8 * 1024 * 1024;
const MAX_HTTP_HEAD: usize = 8192;
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Tls,
    Protocol,
    Limit,
    Consent,
    UnexpectedFile,
    Io,
    Archive,
    Cancelled,
    Storage,
}
type Result<T> = std::result::Result<T, Error>;
#[derive(Debug, PartialEq, Eq)]
pub struct Outcome {
    pub commit: Commit,
    /// Local publication and sender's success report are separate evidence.
    pub sender_notified: bool,
}
fn live(pin: &SessionPin, cancel: &AtomicBool) -> Result<()> {
    if cancel.load(Ordering::Acquire) {
        return Err(Error::Cancelled);
    }
    pin.remaining().map_err(|_| Error::Tls)?;
    Ok(())
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Version {
    #[serde(default)]
    version: Option<u32>,
    #[serde(default)]
    versions: Option<Vec<u32>>,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct SendRequest {
    #[serde(default)]
    task_id: Option<String>,
    #[serde(default)]
    id: Option<String>,
    #[serde(default)]
    sender_id: Option<String>,
    sender_name: String,
    file_name: String,
    mime_type: String,
    file_count: u32,
    total_size: u64,
    #[serde(default)]
    cat_share_text: Option<String>,
    #[serde(default)]
    thumbnail: Option<String>,
}
fn task(r: &SendRequest) -> Option<&str> {
    if r.task_id
        .as_ref()
        .zip(r.id.as_ref())
        .is_some_and(|(a, b)| a != b)
    {
        return None;
    }
    let t = r.task_id.as_deref().or(r.id.as_deref())?;
    (!t.is_empty()
        && t.len() <= 64
        && t.bytes()
            .all(|c| c.is_ascii_alphanumeric() || matches!(c, b'-' | b'_')))
    .then_some(t)
}
fn header(text: &str) -> Result<(u32, &str, &str)> {
    if text.len() > MAX_WIRE {
        return Err(Error::Limit);
    }
    let (h, p) = text.split_once('?').ok_or(Error::Protocol)?;
    let mut f = h.split(':');
    if f.next() != Some("action") {
        return Err(Error::Protocol);
    }
    let id = f
        .next()
        .ok_or(Error::Protocol)?
        .parse::<u32>()
        .map_err(|_| Error::Protocol)?;
    let name = f.next().ok_or(Error::Protocol)?;
    if f.next().is_some() {
        return Err(Error::Protocol);
    }
    Ok((id, name, p))
}
fn send<S: Read + Write>(ws: &mut WebSocket<S>, s: String) -> Result<()> {
    ws.send(Message::text(s)).map_err(|_| Error::Protocol)
}
pub struct Pending<'a, S: Read + Write> {
    pin: &'a SessionPin,
    endpoint: SocketAddrV4,
    ws: WebSocket<SslStream<S>>,
    request: SendRequest,
    id: u32,
}
impl<S: Read + Write> Pending<'_, S> {
    /// A display layer must present this exact file name/size. It is untrusted
    /// text from a one-session pinned peer; do not print it as a log.
    pub fn offered_file(&self) -> (&str, u64) {
        (&self.request.file_name, self.request.total_size)
    }
    pub fn reject(mut self) -> Result<()> {
        let t = task(&self.request).ok_or(Error::Protocol)?;
        let p = serde_json::json!({"taskId":t,"id":t,"type":3,"reason":"declined"});
        send(&mut self.ws, format!("action:1:status?{p}"))
    }
    /// Consumes consent and the pre-known local single-file hash. The provided
    /// HTTPS stream must be the same authorized endpoint, supplied by caller.
    /// No remote request can manufacture the local expected manifest.
    pub fn receive_expected<D: Read + Write>(
        mut self,
        download_stream: D,
        root: PrivateRoot,
        expected: Entry,
        approved: bool,
        batch_name: &str,
        cancel: &AtomicBool,
    ) -> Result<Outcome> {
        if !approved {
            let _ = self.reject();
            return Err(Error::Consent);
        }
        live(self.pin, cancel)?;
        if self.request.file_count != 1
            || self.request.file_name != expected.name
            || self.request.total_size != expected.size
            || expected.size > MAX_TRIAL_FILE
        {
            let _ = self.reject();
            return Err(Error::UnexpectedFile);
        }
        let t = task(&self.request).ok_or(Error::Protocol)?.to_owned();
        let approved = receive_fixture::approved_known_fixture(expected.clone())
            .map_err(|_| Error::UnexpectedFile)?;
        let mut receiver = Receiver::begin(root, approved).map_err(|_| Error::Storage)?;
        // TLS must succeed before ACK, so a replaced cert never triggers download.
        let mut tls = self.pin.connect(download_stream).map_err(|_| Error::Tls)?;
        live(self.pin, cancel)?;
        send(&mut self.ws, format!("ack:{}:sendRequest", self.id))?;
        let req = format!(
            "GET /download?taskId={t} HTTP/1.1\r\nHost: {}\r\nAccept: application/zip\r\nConnection: close\r\n\r\n",
            self.endpoint
        );
        tls.write_all(req.as_bytes()).map_err(|_| Error::Io)?;
        tls.flush().map_err(|_| Error::Io)?;
        let mut archive = tempfile::tempfile().map_err(|_| Error::Io)?;
        read_archive(&mut BufReader::new(tls), &mut archive, self.pin, cancel)?;
        single_entry_zip_preflight(&mut archive, &expected.name)?;
        archive.seek(SeekFrom::Start(0)).map_err(|_| Error::Io)?;
        let mut zip = zip::ZipArchive::new(archive).map_err(|_| Error::Archive)?;
        if zip.len() != 1 {
            return Err(Error::Archive);
        }
        let member = zip.by_index(0).map_err(|_| Error::Archive)?;
        if !member.is_file()
            || member.is_symlink()
            || member.encrypted()
            || member.enclosed_name().is_none()
            // Public CatShare sender uses index/name. Only the exact single
            // fixture basename or the exact 0/<basename> is allowed. Receiver
            // always writes the locally approved basename, never ZIP paths.
            || (member.name() != expected.name && member.name() != format!("0/{}",expected.name))
            || member.size() != expected.size
            || (member.size() > 0
                && (member.compressed_size() == 0
                    || member.size() > member.compressed_size().saturating_mul(100)))
        {
            return Err(Error::Archive);
        }
        // Receiver independently verifies exact EOF, SHA-256, destination and
        // no-clobber publish. Pinned session and cancellation checked per read.
        struct Bounded<'a, R> {
            r: R,
            pin: &'a SessionPin,
            cancel: &'a AtomicBool,
        }
        impl<R: Read> Read for Bounded<'_, R> {
            fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
                live(self.pin, self.cancel).map_err(|_| io::Error::other("session ended"))?;
                self.r.read(b)
            }
        }
        receiver
            .receive_next(
                Bounded {
                    r: member,
                    pin: self.pin,
                    cancel,
                },
                cancel,
            )
            .map_err(|_| Error::Storage)?;
        live(self.pin, cancel)?;
        let commit = receiver
            .commit(batch_name, cancel)
            .map_err(|_| Error::Storage)?;
        // Publication already happened: a failed status send cannot undo it.
        let p = serde_json::json!({"taskId":t,"id":t,"type":1,"reason":"ok"});
        let sender_notified = commit == Commit::Published
            && live(self.pin, cancel).is_ok()
            && send(&mut self.ws, format!("action:1:status?{p}")).is_ok();
        Ok(Outcome {
            commit,
            sender_notified,
        })
    }
}
/// Consumes already-authorized stream and runs real TLS+RFC6455 handshake.
/// It does not open sockets or select/change networks. No external data until
/// pin is verified; bounded version exchange, then returns pending consent.
pub fn open<'a, S: Read + Write>(
    pin: &'a SessionPin,
    endpoint: SocketAddrV4,
    stream: S,
    cancel: &AtomicBool,
) -> Result<Pending<'a, S>> {
    live(pin, cancel)?;
    let tls = pin.connect(stream).map_err(|_| Error::Tls)?;
    let config = WebSocketConfig::default()
        .read_buffer_size(4096)
        .write_buffer_size(0)
        .max_write_buffer_size(MAX_WIRE * 2)
        .max_message_size(Some(MAX_WIRE))
        .max_frame_size(Some(MAX_WIRE));
    let url = format!("wss://{endpoint}/websocket");
    let (mut ws, _) =
        client_with_config(url.as_str(), tls, Some(config)).map_err(|_| Error::Protocol)?;
    let mut negotiated = false;
    for _ in 0..16 {
        live(pin, cancel)?;
        let msg = ws.read().map_err(|_| Error::Protocol)?;
        live(pin, cancel)?;
        let text = match msg {
            Message::Text(t) => t,
            Message::Ping(_) | Message::Pong(_) => {
                ws.flush().map_err(|_| Error::Protocol)?;
                continue;
            }
            _ => return Err(Error::Protocol),
        };
        let (id, name, payload) = header(text.as_str())?;
        match name {
            "versionNegotiation" if !negotiated => {
                let v: Version = serde_json::from_str(payload).map_err(|_| Error::Protocol)?;
                if v.version != Some(1)
                    && !v.versions.is_some_and(|v| v.len() <= 8 && v.contains(&1))
                {
                    return Err(Error::Protocol);
                }
                send(
                    &mut ws,
                    format!(r#"ack:{id}:versionNegotiation?{{"version":1,"threadLimit":1}}"#),
                )?;
                negotiated = true;
            }
            "sendRequest" if negotiated => {
                let request: SendRequest =
                    serde_json::from_str(payload).map_err(|_| Error::Protocol)?;
                if task(&request).is_none()
                    || request.file_count != 1
                    || request.total_size > MAX_TRIAL_FILE
                    || request.file_name.len() > 220
                    || request.sender_name.len() > 128
                    || request.mime_type.len() > 128
                    || request.sender_id.as_ref().is_some_and(|v| v.len() > 128)
                    || request.cat_share_text.is_some()
                    || request.thumbnail.as_ref().is_some_and(|v| v.len() > 8192)
                {
                    return Err(Error::UnexpectedFile);
                }
                return Ok(Pending {
                    pin,
                    endpoint,
                    ws,
                    request,
                    id,
                });
            }
            _ => return Err(Error::Protocol),
        }
    }
    Err(Error::Protocol)
}
/// This minimal 4 MiB single-file trial does not need ZIP64, split archives
/// or comments. Check the fixed EOCD before allowing library allocation.
fn single_entry_zip_preflight(archive: &mut (impl Read + Seek), expected: &str) -> Result<()> {
    let size = archive.seek(SeekFrom::End(0)).map_err(|_| Error::Io)?;
    if !(22..=MAX_ARCHIVE).contains(&size) {
        return Err(Error::Archive);
    }
    archive.seek(SeekFrom::End(-22)).map_err(|_| Error::Io)?;
    let mut end = [0u8; 22];
    archive.read_exact(&mut end).map_err(|_| Error::Archive)?;
    if &end[..4] != b"PK\x05\x06"
        || end[4..8] != [0; 4]
        || end[8..12] != [1, 0, 1, 0]
        || end[20..22] != [0; 2]
    {
        return Err(Error::Archive);
    }
    let cd_size = u32::from_le_bytes(end[12..16].try_into().unwrap()) as u64;
    let cd_offset = u32::from_le_bytes(end[16..20].try_into().unwrap()) as u64;
    if cd_size < 46 || cd_size > 65536 || cd_offset.checked_add(cd_size) != Some(size - 22) {
        return Err(Error::Archive);
    }
    // A ZIP reader may present only the central name. Require both raw
    // names to describe the same approved file before decompressing it.
    let mut central = [0u8; 46];
    let mut local = [0u8; 30];
    archive
        .seek(SeekFrom::Start(cd_offset))
        .map_err(|_| Error::Io)?;
    archive
        .read_exact(&mut central)
        .map_err(|_| Error::Archive)?;
    let field = |two: &[u8]| u16::from_le_bytes([two[0], two[1]]) as usize;
    let n = field(&central[28..30]);
    if &central[..4] != b"PK\x01\x02"
        || central[34..36] != [0; 2]
        || central[42..46] != [0; 4]
        || !(1..=222).contains(&n)
        || 46 + n + field(&central[30..32]) + field(&central[32..34]) != cd_size as usize
    {
        return Err(Error::Archive);
    }
    let mut name = vec![0; n];
    archive.read_exact(&mut name).map_err(|_| Error::Archive)?;
    if name != expected.as_bytes() && name != format!("0/{expected}").as_bytes() {
        return Err(Error::Archive);
    }
    archive.seek(SeekFrom::Start(0)).map_err(|_| Error::Io)?;
    archive.read_exact(&mut local).map_err(|_| Error::Archive)?;
    let payload = 30 + n + field(&local[28..30]);
    let compressed = u32::from_le_bytes(central[20..24].try_into().unwrap()) as u64;
    if &local[..4] != b"PK\x03\x04"
        || local[6..10] != central[8..12]
        || field(&local[26..28]) != n
        || payload as u64 + compressed > cd_offset
    {
        return Err(Error::Archive);
    }
    let mut local_name = vec![0; n];
    archive
        .read_exact(&mut local_name)
        .map_err(|_| Error::Archive)?;
    if local_name != name {
        return Err(Error::Archive);
    }
    // Accept signed or unsigned streaming descriptors, but no extra
    // hidden records between the sole entry and the central directory.
    let end_of_data = payload as u64 + compressed;
    let gap = cd_offset - end_of_data;
    if local[6] & 8 == 0 {
        if gap != 0 || local[14..26] != central[16..28] {
            return Err(Error::Archive);
        }
    } else {
        if !matches!(gap, 12 | 16) {
            return Err(Error::Archive);
        }
        archive
            .seek(SeekFrom::Start(end_of_data))
            .map_err(|_| Error::Io)?;
        let mut descriptor = vec![0; gap as usize];
        archive
            .read_exact(&mut descriptor)
            .map_err(|_| Error::Archive)?;
        if (gap == 16 && &descriptor[..4] != b"PK\x07\x08")
            || descriptor[descriptor.len() - 12..] != central[16..28]
        {
            return Err(Error::Archive);
        }
    }
    Ok(())
}
fn read_line_bounded(r: &mut impl BufRead, max: usize) -> Result<Vec<u8>> {
    let mut v = Vec::new();
    loop {
        let b = r.fill_buf().map_err(|_| Error::Io)?;
        if b.is_empty() {
            return Err(Error::Protocol);
        }
        let n = b
            .iter()
            .position(|v| *v == b'\n')
            .map_or(b.len(), |n| n + 1);
        if v.len() + n > max {
            return Err(Error::Limit);
        }
        v.extend_from_slice(&b[..n]);
        r.consume(n);
        if v.last() == Some(&b'\n') {
            return Ok(v);
        }
    }
}
fn read_n(
    r: &mut impl Read,
    w: &mut impl Write,
    mut n: u64,
    buf: &mut [u8; 65536],
    pin: &SessionPin,
    cancel: &AtomicBool,
) -> Result<()> {
    while n > 0 {
        live(pin, cancel)?;
        let len = n.min(buf.len() as u64) as usize;
        let actual = r.read(&mut buf[..len]).map_err(|_| Error::Io)?;
        if actual == 0 {
            return Err(Error::Protocol);
        }
        w.write_all(&buf[..actual]).map_err(|_| Error::Io)?;
        n -= actual as u64;
    }
    Ok(())
}
fn read_archive(
    r: &mut impl BufRead,
    w: &mut impl Write,
    pin: &SessionPin,
    cancel: &AtomicBool,
) -> Result<()> {
    let mut head = Vec::new();
    loop {
        live(pin, cancel)?;
        let line = read_line_bounded(r, MAX_HTTP_HEAD - head.len())?;
        if !line.ends_with(b"\r\n") {
            return Err(Error::Protocol);
        }
        head.extend_from_slice(&line);
        if line == b"\r\n" {
            break;
        }
        if head.len() >= MAX_HTTP_HEAD {
            return Err(Error::Limit);
        }
    }
    let mut headers = [httparse::EMPTY_HEADER; 32];
    let mut res = httparse::Response::new(&mut headers);
    if !res.parse(&head).map_err(|_| Error::Protocol)?.is_complete()
        || res.code != Some(200)
        || res.version != Some(1)
    {
        return Err(Error::Protocol);
    }
    let mut length = None;
    let mut chunked = false;
    for h in res.headers {
        if h.name.eq_ignore_ascii_case("Content-Length") {
            if length.is_some() || h.value.is_empty() || !h.value.iter().all(u8::is_ascii_digit) {
                return Err(Error::Protocol);
            }
            length = Some(
                std::str::from_utf8(h.value)
                    .map_err(|_| Error::Protocol)?
                    .parse::<u64>()
                    .map_err(|_| Error::Protocol)?,
            );
        } else if h.name.eq_ignore_ascii_case("Transfer-Encoding") {
            if chunked || !h.value.eq_ignore_ascii_case(b"chunked") {
                return Err(Error::Protocol);
            }
            chunked = true;
        } else if h.name.eq_ignore_ascii_case("Content-Encoding")
            && !h.value.eq_ignore_ascii_case(b"identity")
        {
            return Err(Error::Protocol);
        }
    }
    if chunked && length.is_some() {
        return Err(Error::Protocol);
    }
    // Reuse one zeroizing buffer even for many tiny HTTP chunks.
    let mut buf = Zeroizing::new([0u8; 65536]);
    if let Some(n) = length {
        if n == 0 || n > MAX_ARCHIVE {
            return Err(Error::Limit);
        }
        return read_n(r, w, n, &mut buf, pin, cancel);
    }
    if !chunked {
        return Err(Error::Protocol);
    }
    let mut total = 0u64;
    loop {
        live(pin, cancel)?;
        let line = read_line_bounded(r, 128)?;
        let s = std::str::from_utf8(line.strip_suffix(b"\r\n").ok_or(Error::Protocol)?)
            .map_err(|_| Error::Protocol)?;
        // No extensions/trailers in this minimal isolated path.
        if s.is_empty() || !s.bytes().all(|c| c.is_ascii_hexdigit()) {
            return Err(Error::Protocol);
        }
        let n = u64::from_str_radix(s, 16).map_err(|_| Error::Protocol)?;
        if n == 0 {
            if total == 0 || read_line_bounded(r, 2)? != b"\r\n" {
                return Err(Error::Protocol);
            }
            return Ok(());
        }
        total = total
            .checked_add(n)
            .filter(|n| *n <= MAX_ARCHIVE)
            .ok_or(Error::Limit)?;
        read_n(r, w, n, &mut buf, pin, cancel)?;
        let mut crlf = [0; 2];
        r.read_exact(&mut crlf).map_err(|_| Error::Io)?;
        if crlf != *b"\r\n" {
            return Err(Error::Protocol);
        }
    }
}
