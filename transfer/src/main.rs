// One user-session service. The shell never handles file contents or sockets.
use serde_json::{json, Value as V};
use std::{
    collections::HashMap,
    fs,
    io::{self, BufRead, BufReader, Write},
    path::PathBuf,
    process::{Command, Stdio},
    sync::{mpsc, Arc, Mutex, OnceLock},
    thread,
    time::{Duration, Instant},
};
use zbus::blocking::Connection;
mod receive;
const BUS: &str = "io.github.lbg2002.LiquidTransfer";
const PATH: &str = "/io/github/lbg2002/LiquidTransfer";
type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;
type Shared = Arc<State>;
fn nonce() -> String {
    let mut b = [0u8; 24];
    openssl::rand::rand_bytes(&mut b).expect("random source");
    b.iter().map(|x| format!("{x:02x}")).collect()
}
struct State {
    config: V,
    base: PathBuf,
    bus: OnceLock<Connection>,
    destinations: Mutex<HashMap<String, Vec<PathBuf>>>,
    received: Mutex<std::collections::VecDeque<String>>,
    cards: Mutex<HashMap<String, V>>,
    replies: Mutex<HashMap<String, mpsc::Sender<String>>>,
    sessions: Mutex<HashMap<String, receive::Session>>,
    idle: Mutex<Instant>,
    discovery: Mutex<receive::Discovery>,
    health: Mutex<receive::Health>,
}
impl State {
    fn signal(&self, name: &str, data: &V) {
        if let Some(bus) = self.bus.get() {
            let _ = bus.emit_signal(None::<&str>, PATH, BUS, name, &(data.to_string(),));
        }
    }
    fn event(self: &Shared, id: &str, mut v: V) {
        v["id"] = json!(id);
        let end = matches!(
            v["phase"].as_str(),
            Some("done" | "error" | "cancelled" | "rejected")
        );
        self.cards.lock().unwrap().insert(id.into(), v.clone());
        self.signal("Changed", &v);
        if end {
            self.replies.lock().unwrap().remove(id);
            *self.idle.lock().unwrap() = Instant::now();
            let state = self.clone();
            let key = id.to_string();
            thread::spawn(move || {
                thread::sleep(Duration::from_secs(7));
                state.cards.lock().unwrap().remove(&key);
                state.destinations.lock().unwrap().remove(&key);
                state.signal("Changed", &json!({"id":key,"phase":"remove"}));
            });
        }
    }
    // Match a button to a completed local receipt. No paths from the caller.
    fn destination(&self, id: &str, action: &str) -> Option<Vec<PathBuf>> {
        let files = self.destinations.lock().ok()?.get(id)?.clone();
        let folder = files.first()?.parent()?.to_owned();
        if !folder.is_dir() || folder.canonicalize().ok()? != folder {
            return None;
        }
        match action {
            "open-folder" => Some(vec![folder]),
            "open" if files.len() > 1 => Some(files),
            "open" if files[0].symlink_metadata().ok()?.is_file() => Some(files),
            _ => None,
        }
    }

    fn open_receipt(&self, id: &str, action: &str) -> bool {
        let Some(targets) = self.destination(id, action) else {
            return false;
        };
        let multiple = targets.len() > 1;
        let child = if multiple {
            Command::new("/usr/bin/python3")
                .args(["-I", "-B"])
                .arg(self.base.join("app/transfer_picker.py"))
                .stdin(Stdio::piped())
                .spawn()
        } else {
            Command::new("/usr/bin/gio")
                .arg("open")
                .arg(&targets[0])
                .spawn()
        };
        let Ok(mut child) = child else { return false };
        // The picker owns a copy so it can outlive the transient island card.
        thread::spawn(move || {
            if let Some(input) = child.stdin.take() {
                let _ = serde_json::to_writer(input, &targets);
            }
            let _ = child.wait();
        });
        true
    }
    fn reserve(&self, id: &str) -> Result<mpsc::Receiver<String>> {
        let mut jobs = self.replies.lock().unwrap();
        if jobs.len() >= 4 {
            return Err("同时传输已达上限".into());
        }
        let (tx, rx) = mpsc::channel();
        jobs.insert(id.into(), tx);
        Ok(rx)
    }
}
struct Service(Shared);
#[zbus::interface(name = "io.github.lbg2002.LiquidTransfer")]
impl Service {
    fn take_received(&self) -> Vec<String> {
        self.0.received.lock().unwrap().drain(..).collect()
    }
    fn snapshot(&self) -> String {
        let h = self.0.health.lock().unwrap();
        json!({"cards":self.0.cards.lock().unwrap().values().cloned().collect::<Vec<_>>(),
            "status":h.status(self.0.config["mode"].as_str().unwrap_or("off")),
            "mode":self.0.config["mode"],"online":true,"build_revision":option_env!("LIQUID_TRANSFER_BUILD_SHA").unwrap_or("unknown"),"tcp_ready":h.tcp,"udp_ready":h.udp,
            "port":receive::PORT,"last_error":h.error}).to_string()
    }
    fn resume(&self) -> bool {
        receive::resume(&self.0)
    }
    fn discover(&self) -> bool {
        receive::discover(&self.0)
    }
    fn respond(&self, id: &str, action: &str) -> bool {
        if matches!(action, "open" | "open-folder") {
            return self.0.open_receipt(id, action);
        }
        if !matches!(action, "accept" | "reject" | "cancel") {
            return false;
        }
        let tx = self.0.replies.lock().unwrap().get(id).cloned();
        if action == "cancel" && receive::cancel(&self.0, id, None) {
            return true;
        }
        tx.is_some_and(|t| t.send(action.into()).is_ok())
    }
    fn send(&self, request: &str) -> zbus::fdo::Result<String> {
        if request.len() > 1024 * 1024 {
            return Err(zbus::fdo::Error::InvalidArgs("too large".into()));
        }
        let id = nonce();
        let state = self.0.clone();
        let rx = state
            .reserve(&id)
            .map_err(|e| zbus::fdo::Error::Failed(e.to_string()))?;
        let input = request.to_owned();
        let key = id.clone();
        thread::spawn(move || {
            if let Err(e) = send_worker(&state, &key, input, rx) {
                state.event(&key, json!({"phase":"error","message":e.to_string()}))
            }
        });
        Ok(id)
    }
    fn stop(&self) -> bool {
        if !self.0.replies.lock().unwrap().is_empty() {
            return false;
        }
        thread::spawn(|| {
            thread::sleep(Duration::from_millis(100));
            std::process::exit(0)
        });
        true
    }
}
fn send_worker(state: &Shared, id: &str, input: String, rx: mpsc::Receiver<String>) -> Result<()> {
    let mut child = Command::new("/usr/bin/python3")
        .args(["-I", "-B"])
        .arg(state.base.join("app/transfer_worker.py"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()?;
    let mut pipe = child.stdin.take().unwrap();
    writeln!(pipe, "{input}")?;
    let mut last = Instant::now() - Duration::from_secs(1);
    let mut terminal = false;
    let (tx, lines) = mpsc::sync_channel(8);
    let out = child.stdout.take().unwrap();
    thread::spawn(move || {
        for line in BufReader::new(out)
            .lines()
            .map_while(std::result::Result::ok)
        {
            if tx.send(line).is_err() {
                break;
            }
        }
    });
    let mut cancelling = None;
    loop {
        if rx.try_recv().is_ok() && cancelling.is_none() {
            let _ = writeln!(pipe, "cancel");
            cancelling = Some(Instant::now());
        }
        if cancelling.is_some_and(|t| t.elapsed() > Duration::from_secs(2)) {
            let _ = child.kill();
            break;
        }
        match lines.recv_timeout(Duration::from_millis(150)) {
            Ok(line) => {
                let Ok(v) = serde_json::from_str::<V>(&line) else {
                    continue;
                };
                if v["phase"] == "uploading"
                    && v["sent_bytes"].as_u64() != Some(0)
                    && last.elapsed() < Duration::from_millis(200)
                {
                    continue;
                }
                last = Instant::now();
                terminal = matches!(
                    v["phase"].as_str(),
                    Some("error" | "rejected" | "cancelled" | "done")
                );
                state.event(id, v);
                if terminal {
                    break;
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => continue,
            Err(_) => break,
        }
    }
    drop(pipe);
    child.wait()?;
    if !terminal {
        state.event(
            id,
            if cancelling.is_some() {
                json!({"phase":"cancelled"})
            } else {
                json!({"phase":"error","message":"发送进程退出"})
            },
        );
    }
    Ok(())
}
fn main() -> Result<()> {
    let base = PathBuf::from(std::env::args_os().nth(1).ok_or("missing root")?);
    let config: V = serde_json::from_str(&fs::read_to_string(
        std::env::args_os().nth(2).ok_or("missing config")?,
    )?)?;
    let smart = config["mode"] == "smart";
    if !smart && config["mode"] != "eco" {
        return Ok(());
    }
    let state = Arc::new(State {
        base,
        config,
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
    let conn = zbus::blocking::connection::Builder::session()?
        .name(BUS)?
        .serve_at(PATH, Service(state.clone()))?
        .build()?;
    state.bus.set(conn).ok();
    if smart {
        receive::listen(state.clone());
        loop {
            thread::park()
        }
    }
    loop {
        thread::sleep(Duration::from_secs(15));
        if state.replies.lock().unwrap().is_empty()
            && state.idle.lock().unwrap().elapsed() > Duration::from_secs(12)
        {
            return Ok(());
        }
    }
}
