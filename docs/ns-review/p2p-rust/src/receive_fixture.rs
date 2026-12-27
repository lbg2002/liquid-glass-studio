//! Isolated local data-plane reference. No GATT, sockets, network, CLI or
//! production activation; caller may only supply synthetic data in NS-01.
//! This defines a synthetic signed-manifest format, NOT an MTA/Honor protocol.
use crate::{EvidenceWindow, Proof, p256_spki};
use openssl::{rand::rand_bytes, sha::Sha256};
use std::{
    collections::HashSet,
    ffi::CString,
    fs::File,
    io::{Read, Write},
    os::{
        fd::{AsRawFd, FromRawFd},
        unix::fs::MetadataExt,
    },
    sync::atomic::{AtomicBool, Ordering},
};
use zeroize::Zeroizing;

const MAX_FILES: usize = 512;
const MAX_FILE: u64 = 8 * 1024 * 1024 * 1024;
const MAX_TOTAL: u64 = 16 * 1024 * 1024 * 1024;

#[derive(Debug, PartialEq, Eq)]
pub enum Error {
    Manifest,
    Authentication,
    Consent,
    Directory,
    Io,
    Duplicate,
    Space,
    Cancelled,
    Size,
    Digest,
    Incomplete,
    Failed,
    Collision,
}
type Result<T> = std::result::Result<T, Error>;

#[derive(Clone)]
pub struct Entry {
    pub name: String,
    pub size: u64,
    pub sha256: [u8; 32],
}
fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 220
        && !name.starts_with('.')
        && !name.contains(['/', '\\'])
        && !name
            .chars()
            .any(|c| c.is_control() || matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'))
}
/// Canonical synthetic serialization: domain, count, ordered name lengths/name,
/// file sizes and raw hashes. No parsing of remote JSON or protocol guessing.
pub fn manifest_digest(entries: &[Entry]) -> Result<[u8; 32]> {
    if entries.is_empty() || entries.len() > MAX_FILES {
        return Err(Error::Manifest);
    }
    let mut names = HashSet::new();
    let mut total = 0u64;
    let mut h = Sha256::new();
    h.update(b"NS01-OFFLINE-MANIFEST-v1\0");
    h.update(&(entries.len() as u32).to_be_bytes());
    for e in entries {
        if !valid_name(&e.name) || !names.insert(e.name.as_str()) || e.size > MAX_FILE {
            return Err(Error::Manifest);
        }
        total = total
            .checked_add(e.size)
            .filter(|n| *n <= MAX_TOTAL)
            .ok_or(Error::Manifest)?;
        h.update(&(e.name.len() as u16).to_be_bytes());
        h.update(e.name.as_bytes());
        h.update(&e.size.to_be_bytes());
        h.update(&e.sha256);
    }
    Ok(h.finish())
}
pub struct ManifestWindow(EvidenceWindow);
pub struct VerifiedManifest(Vec<Entry>);
pub struct ApprovedManifest(Vec<Entry>);
/// Only from local pre-known fixture expectation after explicit approval in the
/// pinned-session native trial. Never constructs a manifest from peer metadata.
pub(crate) fn approved_known_fixture(expected: Entry) -> Result<ApprovedManifest> {
    let entries = vec![expected];
    manifest_digest(&entries)?;
    Ok(ApprovedManifest(entries))
}
impl ManifestWindow {
    /// Must come from an independent, pre-established trusted issuer/key, not
    /// the source of the manifest or first observed BLE data. Only synthetic
    /// trusted keys are available for this experiment.
    pub fn begin(trusted_spki: &[u8]) -> Option<Self> {
        p256_spki(trusted_spki)?;
        Some(Self(EvidenceWindow::begin(trusted_spki)?))
    }
    pub fn nonce(&self) -> [u8; 32] {
        self.0.nonce()
    }
    /// Caller has to verify actual TLS separately before using its exact leaf.
    /// Consumes the challenge even on bad input; no downgrade or retry.
    pub fn verify(
        mut self,
        entries: Vec<Entry>,
        synthetic_tls_leaf: &[u8],
        signature: &[u8],
    ) -> Result<VerifiedManifest> {
        let digest = manifest_digest(&entries)?;
        if self.0.verify(synthetic_tls_leaf, &digest, signature) != Proof::OfflineEvidenceVerified {
            return Err(Error::Authentication);
        }
        Ok(VerifiedManifest(entries))
    }
}
impl VerifiedManifest {
    /// UI must obtain explicit consent to this exact verified manifest. No UI
    /// or production caller exists; fixtures provide their own consent flag.
    pub fn entries(&self) -> &[Entry] {
        &self.0
    }
    pub fn approve(self, consent: bool) -> Result<ApprovedManifest> {
        if consent {
            Ok(ApprovedManifest(self.0))
        } else {
            Err(Error::Consent)
        }
    }
}

/// A private destination directory is supplied as an existing directory handle,
/// not a peer path. All operations thereafter are relative to pinned descriptors.
/// Only the owner's private directories are accepted by this fixture.
pub struct PrivateRoot(File);
impl PrivateRoot {
    pub fn from_handle(root: File) -> Result<Self> {
        let m = root.metadata().map_err(|_| Error::Directory)?;
        // SAFETY: no arguments, no mutation.
        let uid = unsafe { libc::geteuid() };
        if !m.is_dir() || m.uid() != uid || m.mode() & 0o777 != 0o700 {
            return Err(Error::Directory);
        }
        Ok(Self(root))
    }
}
fn cname(name: &str) -> Result<CString> {
    CString::new(name).map_err(|_| Error::Directory)
}
fn openat(parent: &File, name: &CString, flags: i32, mode: libc::mode_t) -> Result<File> {
    // SAFETY: valid descriptor, NUL-terminated name, mode used with O_CREAT.
    let fd = unsafe { libc::openat(parent.as_raw_fd(), name.as_ptr(), flags, mode) };
    if fd < 0 {
        return Err(Error::Io);
    }
    // SAFETY: successful open returned a new owned descriptor.
    Ok(unsafe { File::from_raw_fd(fd) })
}
fn stat_at(dir: &File, name: &CString) -> Option<(u64, u64)> {
    let mut st = std::mem::MaybeUninit::<libc::stat>::uninit();
    // SAFETY: initialized by fstatat on success, never follows symbolic links.
    if unsafe {
        libc::fstatat(
            dir.as_raw_fd(),
            name.as_ptr(),
            st.as_mut_ptr(),
            libc::AT_SYMLINK_NOFOLLOW,
        )
    } != 0
    {
        return None;
    }
    let st = unsafe { st.assume_init() };
    Some((st.st_dev as u64, st.st_ino as u64))
}
fn identity(f: &File) -> Result<(u64, u64)> {
    let m = f.metadata().map_err(|_| Error::Io)?;
    Ok((m.dev(), m.ino()))
}
fn unlink_owned(dir: &File, name: &CString, id: (u64, u64), flags: i32) {
    if stat_at(dir, name) == Some(id) {
        // SAFETY: pinned descriptor and validated name. Never recurse.
        unsafe { libc::unlinkat(dir.as_raw_fd(), name.as_ptr(), flags) };
    }
}
struct Staged {
    name: CString,
    id: (u64, u64),
}
pub struct Receiver {
    root: PrivateRoot,
    stage: File,
    stage_name: CString,
    stage_id: (u64, u64),
    manifest: Vec<Entry>,
    staged: Vec<Staged>,
    failed: bool,
    published: bool,
}
#[derive(Debug, PartialEq, Eq)]
pub enum Commit {
    Published,
    PublishedDurabilityUnknown,
}

impl Receiver {
    /// Called after verified, explicitly approved manifest. Each session
    /// creates an exclusive private staging directory and tracks owned files.
    pub fn begin(root: PrivateRoot, approved: ApprovedManifest) -> Result<Self> {
        // This is a preflight only; later concurrent allocation can still
        // cause write failures, which must abort the batch.
        let mut stats = std::mem::MaybeUninit::<libc::statvfs>::uninit();
        // SAFETY: valid pinned directory descriptor; initialized on success.
        if unsafe { libc::fstatvfs(root.0.as_raw_fd(), stats.as_mut_ptr()) } != 0 {
            return Err(Error::Io);
        }
        let stats = unsafe { stats.assume_init() };
        let free = (stats.f_bavail as u64).saturating_mul(stats.f_frsize as u64);
        let total: u64 = approved.0.iter().map(|e| e.size).sum();
        if free < total.saturating_add(16 * 1024 * 1024) {
            return Err(Error::Space);
        }
        let mut random = [0u8; 16];
        rand_bytes(&mut random).map_err(|_| Error::Io)?;
        let suffix = random
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect::<String>();
        let stage_name = cname(&format!(".ns01-stage-{suffix}"))?;
        // SAFETY: exclusive mkdir at owner-private root, no path traversal.
        if unsafe { libc::mkdirat(root.0.as_raw_fd(), stage_name.as_ptr(), 0o700) } != 0 {
            return Err(Error::Io);
        }
        let Some(stage_id) = stat_at(&root.0, &stage_name) else {
            return Err(Error::Io);
        };
        let stage = match openat(
            &root.0,
            &stage_name,
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC,
            0,
        ) {
            Ok(f) if identity(&f).ok() == Some(stage_id) => f,
            _ => {
                unlink_owned(&root.0, &stage_name, stage_id, libc::AT_REMOVEDIR);
                return Err(Error::Directory);
            }
        };
        Ok(Self {
            root,
            stage,
            stage_name,
            stage_id,
            manifest: approved.0,
            staged: Vec::new(),
            failed: false,
            published: false,
        })
    }
    fn cleanup(&mut self) {
        if self.published {
            return;
        }
        for f in self.staged.drain(..) {
            unlink_owned(&self.stage, &f.name, f.id, 0);
        }
        unlink_owned(
            &self.root.0,
            &self.stage_name,
            self.stage_id,
            libc::AT_REMOVEDIR,
        );
    }
    pub fn abort(&mut self) {
        self.failed = true;
        self.cleanup();
    }
    /// Sequential bounded input streams. Reader must represent exactly one
    /// file (EOF after contents); blocking I/O deadlines belong to the caller.
    /// Cancellation is checked around every read/write and before commit.
    pub fn receive_next(&mut self, mut r: impl Read, cancel: &AtomicBool) -> Result<()> {
        if self.failed || self.published {
            return Err(Error::Failed);
        }
        let result = self.receive_inner(&mut r, cancel);
        if result.is_err() {
            self.abort()
        }
        result
    }
    fn receive_inner(&mut self, r: &mut impl Read, cancel: &AtomicBool) -> Result<()> {
        if cancel.load(Ordering::Acquire) {
            return Err(Error::Cancelled);
        }
        let entry = self
            .manifest
            .get(self.staged.len())
            .ok_or(Error::Duplicate)?;
        let name = cname(&entry.name)?;
        let mut file = openat(
            &self.stage,
            &name,
            libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_NOFOLLOW | libc::O_CLOEXEC,
            0o600,
        )?;
        let id = identity(&file)?;
        self.staged.push(Staged { name, id });
        let mut remaining = entry.size;
        let mut hash = Sha256::new();
        let mut buf = Zeroizing::new([0u8; 65536]);
        while remaining > 0 {
            if cancel.load(Ordering::Acquire) {
                return Err(Error::Cancelled);
            }
            let limit = remaining.min(buf.len() as u64) as usize;
            let actual = r.read(&mut buf[..limit]).map_err(|_| Error::Io)?;
            if actual == 0 || actual > limit {
                return Err(Error::Size);
            }
            if cancel.load(Ordering::Acquire) {
                return Err(Error::Cancelled);
            }
            file.write_all(&buf[..actual]).map_err(|_| Error::Io)?;
            hash.update(&buf[..actual]);
            remaining -= actual as u64;
        }
        if cancel.load(Ordering::Acquire) {
            return Err(Error::Cancelled);
        }
        if r.read(&mut buf[..1]).map_err(|_| Error::Io)? != 0 {
            return Err(Error::Size);
        }
        if cancel.load(Ordering::Acquire) {
            return Err(Error::Cancelled);
        }
        if hash.finish() != entry.sha256 {
            return Err(Error::Digest);
        }
        file.sync_all().map_err(|_| Error::Io)?;
        Ok(())
    }
    /// Atomic batch publication by Linux renameat2(RENAME_NOREPLACE). All
    /// members must match manifest; no partial visible final destination.
    /// This must fail closed on unsupported filesystems/kernels.
    pub fn commit(mut self, batch_name: &str, cancel: &AtomicBool) -> Result<Commit> {
        if self.failed || self.published {
            return Err(Error::Failed);
        }
        if cancel.load(Ordering::Acquire) {
            return Err(Error::Cancelled);
        }
        if self.staged.len() != self.manifest.len() {
            return Err(Error::Incomplete);
        }
        if !valid_name(batch_name) {
            return Err(Error::Directory);
        }
        if stat_at(&self.root.0, &self.stage_name) != Some(self.stage_id)
            || self
                .staged
                .iter()
                .any(|f| stat_at(&self.stage, &f.name) != Some(f.id))
        {
            return Err(Error::Directory);
        }
        // Check the entire private directory against our inventory. A
        // foreign/unexpected file is never published or recursively removed.
        let anchored = format!("/proc/self/fd/{}", self.stage.as_raw_fd());
        let mut count = 0usize;
        for item in std::fs::read_dir(anchored).map_err(|_| Error::Directory)? {
            let item = item.map_err(|_| Error::Directory)?;
            let leaf = item.file_name();
            let Some(name) = leaf.to_str() else {
                return Err(Error::Directory);
            };
            if !self
                .staged
                .iter()
                .any(|f| f.name.as_bytes() == name.as_bytes())
            {
                return Err(Error::Directory);
            }
            count += 1;
        }
        if count != self.staged.len() {
            return Err(Error::Directory);
        }
        self.stage.sync_all().map_err(|_| Error::Io)?;
        let dest = cname(batch_name)?;
        if cancel.load(Ordering::Acquire) {
            return Err(Error::Cancelled);
        }
        // SAFETY: same owner-private parent, pinned fd, validated leaf names;
        // NOREPLACE makes publication exclusive even if destination races.
        let rc = unsafe {
            libc::renameat2(
                self.root.0.as_raw_fd(),
                self.stage_name.as_ptr(),
                self.root.0.as_raw_fd(),
                dest.as_ptr(),
                libc::RENAME_NOREPLACE,
            )
        };
        if rc != 0 {
            return Err(
                if std::io::Error::last_os_error().raw_os_error() == Some(libc::EEXIST) {
                    Error::Collision
                } else {
                    Error::Io
                },
            );
        }
        self.published = true;
        // Rename is the linearization point; cancel after this cannot unpublish.
        // Report a separate outcome if directory fsync cannot confirm durability.
        Ok(if self.root.0.sync_all().is_ok() {
            Commit::Published
        } else {
            Commit::PublishedDurabilityUnknown
        })
    }
}
impl Drop for Receiver {
    fn drop(&mut self) {
        self.cleanup()
    }
}
