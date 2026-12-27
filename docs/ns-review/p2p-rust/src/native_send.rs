//! MTA reference single-file sender data plane: server WSS negotiation and
//! one HTTPS ZIP download. Does not bind/listen, advertise, create a group,
//! or establish phone identity. Only caller-owned, independently authenticated
//! isolated streams may be passed in. No live CLI or automatic fallback.
//! Public wire evidence: cattysend c0b2c757 transfer/{protocol,sender_server}.rs;
//! CatShare 034a52b6 P2pSenderService.kt (one TLS server, /websocket, /download,
//! archived index/basename). Neither proves real Honor reverse compatibility.
use crate::receive_fixture::{Entry, manifest_digest};
use openssl::{
    asn1::Asn1Time,
    pkey::{PKey, Private},
    rand::rand_bytes,
    sha::sha256,
    ssl::{SslAcceptor, SslMethod, SslStream, SslVersion},
    x509::X509,
};
use serde::Deserialize;
use std::{
    fs::File,
    io::{BufRead, BufReader, Cursor, Read, Seek, SeekFrom, Write},
    net::SocketAddrV4,
    os::unix::fs::MetadataExt,
    sync::atomic::{AtomicBool, Ordering},
    time::{Duration, Instant},
};
use tungstenite::{
    Message, WebSocket, accept_hdr_with_config,
    handshake::server::{ErrorResponse, Request, Response},
    protocol::WebSocketConfig,
};
use zeroize::Zeroizing;

const MAX_FILE: u64 = 4 * 1024 * 1024;
const MAX_ARCHIVE: usize = 8 * 1024 * 1024;
const MAX_WIRE: usize = 16384;
const MAX_HEAD: usize = 8192;
const MAX_SESSION: Duration = Duration::from_secs(180);
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Consent,
    File,
    Integrity,
    Limit,
    Tls,
    Protocol,
    Io,
    Cancelled,
    Expired,
    Peer,
    Rejected,
}
type Result<T> = std::result::Result<T, Error>;
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Outcome {
    PeerReportedSuccess,
}

pub struct PreparedFile {
    entry: Entry,
    archive: Zeroizing<Vec<u8>>,
    mime: String,
}
impl PreparedFile {
    /// The UI furnishes one locally selected open file and its known digest;
    /// it must not derive either from inbound network data. Snapshot bounded
    /// bytes before offering metadata, then never open/reopen a network path.
    pub fn from_selected(mut file: File, entry: Entry, mime: &str, approved: bool) -> Result<Self> {
        if !approved {
            return Err(Error::Consent);
        }
        manifest_digest(std::slice::from_ref(&entry)).map_err(|_| Error::File)?;
        if entry.size > MAX_FILE {
            return Err(Error::Limit);
        }
        if mime.len() > 128
            || mime.split_once('/').is_none_or(|(a, b)| {
                [a, b].iter().any(|x| {
                    x.is_empty()
                        || !x.bytes().all(|c| {
                            c.is_ascii_alphanumeric() || matches!(c, b'-' | b'+' | b'.' | b'_')
                        })
                })
            })
        {
            return Err(Error::File);
        }
        let before = file.metadata().map_err(|_| Error::File)?;
        if !before.is_file() || before.len() != entry.size {
            return Err(Error::File);
        }
        file.seek(SeekFrom::Start(0)).map_err(|_| Error::Io)?;
        let mut bytes = Zeroizing::new(Vec::with_capacity(entry.size as usize));
        (&mut file)
            .take(entry.size + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| Error::Io)?;
        let after = file.metadata().map_err(|_| Error::File)?;
        if bytes.len() as u64 != entry.size
            || sha256(&bytes) != entry.sha256
            || (
                before.dev(),
                before.ino(),
                before.len(),
                before.mtime(),
                before.mtime_nsec(),
                before.ctime(),
                before.ctime_nsec(),
            ) != (
                after.dev(),
                after.ino(),
                after.len(),
                after.mtime(),
                after.mtime_nsec(),
                after.ctime(),
                after.ctime_nsec(),
            )
        {
            return Err(Error::Integrity);
        }
        // Stored ZIP avoids compression ratio surprises and bounds memory.
        let mut z = zip::ZipWriter::new(Cursor::new(Vec::new()));
        z.start_file(
            format!("0/{}", entry.name),
            zip::write::SimpleFileOptions::default()
                .compression_method(zip::CompressionMethod::Stored),
        )
        .map_err(|_| Error::File)?;
        z.write_all(&bytes).map_err(|_| Error::Io)?;
        let archive = Zeroizing::new(z.finish().map_err(|_| Error::File)?.into_inner());
        if archive.len() > MAX_ARCHIVE {
            return Err(Error::Limit);
        }
        Ok(Self {
            entry,
            archive,
            mime: mime.to_owned(),
        })
    }
    pub fn manifest(&self) -> &Entry {
        &self.entry
    }
}

/// Local server identity. The same exact key/cert is used on both streams;
/// the remote receiver must independently pin this fingerprint. Reference
/// MTA does not authenticate TLS clients: authentication of BOTH input
/// streams by an isolated per-peer transport is a separate prerequisite.
pub struct Session {
    acceptor: SslAcceptor,
    digest: [u8; 32],
    endpoint: SocketAddrV4,
    started: Instant,
    task: String,
    offered: AtomicBool,
    download: AtomicBool,
}
fn token() -> Result<String> {
    let mut b = [0u8; 32];
    rand_bytes(&mut b).map_err(|_| Error::Tls)?;
    Ok(b.iter().map(|v| format!("{v:02x}")).collect())
}
impl Session {
    pub fn new(
        cert: X509,
        key: PKey<Private>,
        expected: [u8; 32],
        endpoint: SocketAddrV4,
        approved: bool,
    ) -> Result<Self> {
        if !approved {
            return Err(Error::Consent);
        }
        let der = cert.to_der().map_err(|_| Error::Tls)?;
        let now = Asn1Time::days_from_now(0).map_err(|_| Error::Tls)?;
        if der.len() > 16384
            || sha256(&der) != expected
            || cert.not_before() > now.as_ref()
            || cert.not_after() < now.as_ref()
            || endpoint.port() == 0
            || endpoint.ip().is_unspecified()
        {
            return Err(Error::Tls);
        }
        let mut a = SslAcceptor::mozilla_intermediate_v5(SslMethod::tls_server())
            .map_err(|_| Error::Tls)?;
        a.set_min_proto_version(Some(SslVersion::TLS1_2))
            .map_err(|_| Error::Tls)?;
        a.set_certificate(&cert).map_err(|_| Error::Tls)?;
        a.set_private_key(&key).map_err(|_| Error::Tls)?;
        a.check_private_key().map_err(|_| Error::Tls)?;
        Ok(Self {
            acceptor: a.build(),
            digest: expected,
            endpoint,
            started: Instant::now(),
            task: token()?,
            offered: AtomicBool::new(false),
            download: AtomicBool::new(false),
        })
    }
    pub fn fingerprint(&self) -> [u8; 32] {
        self.digest
    }
    fn live(&self, cancel: &AtomicBool) -> Result<()> {
        if cancel.load(Ordering::Acquire) {
            return Err(Error::Cancelled);
        }
        if self.started.elapsed() >= MAX_SESSION {
            return Err(Error::Expired);
        }
        Ok(())
    }
    /// Caller verifies actual stream identity, not a name or source IP alone,
    /// and supplies bounded read/write operations. The verifier is mandatory
    /// and called before TLS; false never sends metadata. No listening API.
    pub fn offer<'a, S: Read + Write>(
        &'a self,
        stream: S,
        authorize: impl FnOnce(&S) -> bool,
        file: PreparedFile,
        sender_name: &str,
        cancel: &AtomicBool,
    ) -> Result<Pending<'a, S>> {
        self.live(cancel)?;
        if self.offered.swap(true, Ordering::AcqRel) || !authorize(&stream) {
            return Err(Error::Peer);
        }
        if sender_name.is_empty()
            || sender_name.len() > 128
            || sender_name.chars().any(|c| {
                c.is_control() || matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}')
            })
        {
            return Err(Error::File);
        }
        let tls = self.acceptor.accept(stream).map_err(|_| Error::Tls)?;
        let endpoint = self.endpoint.to_string();
        let config = WebSocketConfig::default()
            .read_buffer_size(4096)
            .write_buffer_size(0)
            .max_write_buffer_size(MAX_WIRE * 2)
            .max_message_size(Some(MAX_WIRE))
            .max_frame_size(Some(MAX_WIRE));
        let mut ws = accept_hdr_with_config(
            tls,
            |req: &Request, resp: Response| -> std::result::Result<Response, ErrorResponse> {
                if req
                    .uri()
                    .path_and_query()
                    .is_some_and(|p| p.as_str() == "/websocket")
                    && req.headers().get_all("host").iter().count() == 1
                    && req
                        .headers()
                        .get("host")
                        .is_some_and(|h| h.as_bytes() == endpoint.as_bytes())
                {
                    Ok(resp)
                } else {
                    Err(tungstenite::http::Response::builder()
                        .status(400)
                        .body(None)
                        .unwrap())
                }
            },
            Some(config),
        )
        .map_err(|_| Error::Protocol)?;
        self.live(cancel)?;
        send(
            &mut ws,
            r#"action:0:versionNegotiation?{"version":1,"versions":[1]}"#.into(),
        )?;
        let ack = read_text(&mut ws, self, cancel)?;
        let version = ack
            .strip_prefix("ack:0:versionNegotiation?")
            .ok_or(Error::Protocol)?;
        let v: Version = serde_json::from_str(version).map_err(|_| Error::Protocol)?;
        if v.version != 1 || v.thread_limit.is_some_and(|x| x == 0 || x > 64) {
            return Err(Error::Protocol);
        }
        let json = serde_json::json!({"taskId":self.task,"id":self.task,"senderId":self.task,"senderName":sender_name,"fileName":file.entry.name,"mimeType":file.mime,"fileCount":1,"totalSize":file.entry.size});
        send(&mut ws, format!("action:1:sendRequest?{json}"))?;
        Ok(Pending {
            session: self,
            ws,
            file,
        })
    }
    /// Open only the authorized second stream. May run concurrently with
    /// Pending::wait_decision: receiver verifies HTTPS TLS before WS ACK.
    /// Does not read or return any file data before the separate ACK gate.
    pub fn accept_download<'a, D: Read + Write>(
        &'a self,
        stream: D,
        authorize: impl FnOnce(&D) -> bool,
        cancel: &AtomicBool,
    ) -> Result<Download<'a, D>> {
        self.live(cancel)?;
        if !self.offered.load(Ordering::Acquire)
            || self.download.swap(true, Ordering::AcqRel)
            || !authorize(&stream)
        {
            return Err(Error::Peer);
        }
        let tls = self.acceptor.accept(stream).map_err(|_| Error::Tls)?;
        self.live(cancel)?;
        Ok(Download { session: self, tls })
    }
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Version {
    version: u32,
    #[serde(default)]
    thread_limit: Option<u32>,
}
#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Status {
    #[serde(default)]
    task_id: Option<String>,
    #[serde(default)]
    id: Option<String>,
    #[serde(rename = "type")]
    kind: u32,
    #[serde(default)]
    reason: Option<String>,
}
fn send<S: Read + Write>(ws: &mut WebSocket<S>, m: String) -> Result<()> {
    ws.send(Message::text(m)).map_err(|_| Error::Protocol)
}
fn read_text<S: Read + Write>(
    ws: &mut WebSocket<S>,
    s: &Session,
    cancel: &AtomicBool,
) -> Result<String> {
    for _ in 0..16 {
        s.live(cancel)?;
        let message = ws.read().map_err(|_| Error::Protocol)?;
        // A blocking read may outlive consent or the session budget.
        s.live(cancel)?;
        match message {
            Message::Text(t) if t.len() <= MAX_WIRE => return Ok(t.to_string()),
            Message::Ping(_) | Message::Pong(_) => ws.flush().map_err(|_| Error::Protocol)?,
            _ => return Err(Error::Protocol),
        }
    }
    Err(Error::Protocol)
}
fn status<S: Read + Write>(ws: &mut WebSocket<S>, s: &Session, m: &str) -> Result<u32> {
    let (h, p) = m.split_once('?').ok_or(Error::Protocol)?;
    let id = h
        .strip_prefix("action:")
        .and_then(|x| x.strip_suffix(":status"))
        .and_then(|x| x.parse::<u32>().ok())
        .ok_or(Error::Protocol)?;
    let st: Status = serde_json::from_str(p).map_err(|_| Error::Protocol)?;
    if st
        .task_id
        .as_ref()
        .zip(st.id.as_ref())
        .is_some_and(|(a, b)| a != b)
        || st.task_id.as_deref().or(st.id.as_deref()) != Some(s.task.as_str())
        || st.reason.as_ref().is_some_and(|v| v.len() > 256)
    {
        return Err(Error::Protocol);
    }
    if !matches!(st.kind, 1 | 3) {
        return Err(Error::Protocol);
    }
    // A peer report remains evidence even if it already closed before ACK.
    let _ = send(ws, format!("ack:{id}:status"));
    Ok(st.kind)
}
pub struct Pending<'a, S: Read + Write> {
    session: &'a Session,
    ws: WebSocket<SslStream<S>>,
    file: PreparedFile,
}
pub struct Accepted<'a, S: Read + Write>(Pending<'a, S>);
pub struct Download<'a, D: Read + Write> {
    session: &'a Session,
    tls: SslStream<D>,
}
impl<'a, S: Read + Write> Pending<'a, S> {
    pub fn wait_decision(mut self, cancel: &AtomicBool) -> Result<Accepted<'a, S>> {
        let m = read_text(&mut self.ws, self.session, cancel)?;
        if m == "ack:1:sendRequest" {
            return Ok(Accepted(self));
        }
        if status(&mut self.ws, self.session, &m)? == 3 {
            return Err(Error::Rejected);
        }
        Err(Error::Protocol)
    }
}
fn read_head(r: &mut impl BufRead, s: &Session, cancel: &AtomicBool) -> Result<Vec<u8>> {
    let mut h = Vec::new();
    loop {
        s.live(cancel)?;
        let b = r.fill_buf().map_err(|_| Error::Io)?;
        if b.is_empty() {
            return Err(Error::Protocol);
        };
        let n = b
            .iter()
            .position(|v| *v == b'\n')
            .map_or(b.len(), |i| i + 1);
        if h.len() + n > MAX_HEAD {
            return Err(Error::Limit);
        }
        h.extend_from_slice(&b[..n]);
        r.consume(n);
        if h.ends_with(b"\r\n\r\n") {
            return Ok(h);
        }
    }
}
impl<S: Read + Write> Accepted<'_, S> {
    /// One exact request on the independently authorized second TLS stream.
    /// No Range, body, duplicate Host, query alias, redirect or download replay.
    /// A peer success status is not independent proof of remote disk contents.
    pub fn transfer<D: Read + Write>(
        self,
        download: Download<'_, D>,
        cancel: &AtomicBool,
    ) -> Result<Outcome> {
        let Pending {
            session,
            mut ws,
            file,
        } = self.0;
        if !std::ptr::eq(session, download.session) {
            return Err(Error::Peer);
        }
        session.live(cancel)?;
        let mut r = BufReader::new(download.tls);
        let head = read_head(&mut r, session, cancel)?;
        if !head
            .split_inclusive(|b| *b == b'\n')
            .all(|line| line.ends_with(b"\r\n"))
        {
            return Err(Error::Protocol);
        }
        let mut headers = [httparse::EMPTY_HEADER; 32];
        let mut req = httparse::Request::new(&mut headers);
        if !req.parse(&head).map_err(|_| Error::Protocol)?.is_complete()
            || req.method != Some("GET")
            || req.version != Some(1)
            || req.path != Some(&format!("/download?taskId={}", session.task))
            || !r.buffer().is_empty()
        {
            return Err(Error::Protocol);
        }
        let host = session.endpoint.to_string();
        let mut host_count = 0;
        for h in req.headers {
            if h.name.eq_ignore_ascii_case("host") {
                host_count += 1;
                if h.value != host.as_bytes() {
                    return Err(Error::Protocol);
                }
            } else if [
                "transfer-encoding",
                "content-length",
                "range",
                "expect",
                "upgrade",
            ]
            .iter()
            .any(|x| h.name.eq_ignore_ascii_case(x))
            {
                return Err(Error::Protocol);
            }
        }
        if host_count != 1 {
            return Err(Error::Protocol);
        }
        let mut tls = r.into_inner();
        let response = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nContent-Length: {}\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n",
            file.archive.len()
        );
        session.live(cancel)?;
        tls.write_all(response.as_bytes()).map_err(|_| Error::Io)?;
        for bytes in file.archive.chunks(65536) {
            session.live(cancel)?;
            tls.write_all(bytes).map_err(|_| Error::Io)?;
        }
        tls.flush().map_err(|_| Error::Io)?;
        drop(tls);
        let m = read_text(&mut ws, session, cancel)?;
        match status(&mut ws, session, &m)? {
            1 => Ok(Outcome::PeerReportedSuccess),
            3 => Err(Error::Rejected),
            _ => Err(Error::Protocol),
        }
    }
}
