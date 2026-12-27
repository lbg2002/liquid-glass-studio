//! Real synthetic temporary-directory I/O only. No installed paths or transport.
use ns01_offline_p2p::receive_fixture::*;
use openssl::{
    ec::{EcGroup, EcKey},
    hash::MessageDigest,
    nid::Nid,
    pkey::{PKey, Private},
    sha::sha256,
    sign::Signer,
};
use std::{
    fs::{self, File},
    io::{self, Read},
    os::unix::fs::{PermissionsExt, symlink},
    path::Path,
    sync::atomic::{AtomicBool, Ordering},
};
use tempfile::TempDir;
const LEAF: &[u8] = b"synthetic authenticated transport leaf";
fn key() -> PKey<Private> {
    PKey::from_ec_key(
        EcKey::generate(&EcGroup::from_curve_name(Nid::X9_62_PRIME256V1).unwrap()).unwrap(),
    )
    .unwrap()
}
fn sig(k: &PKey<Private>, nonce: [u8; 32], leaf: &[u8], entries: &[Entry]) -> Vec<u8> {
    let mut s = Signer::new(MessageDigest::sha256(), k).unwrap();
    s.update(b"NS01-OFFLINE-EVIDENCE-v1\0").unwrap();
    s.update(&nonce).unwrap();
    s.update(&sha256(leaf)).unwrap();
    s.update(&manifest_digest(entries).unwrap()).unwrap();
    s.sign_to_vec().unwrap()
}
fn entry(name: &str, b: &[u8]) -> Entry {
    Entry {
        name: name.into(),
        size: b.len() as u64,
        sha256: sha256(b),
    }
}
fn approve(entries: Vec<Entry>) -> ApprovedManifest {
    let k = key();
    let w = ManifestWindow::begin(&k.public_key_to_der().unwrap()).unwrap();
    let signature = sig(&k, w.nonce(), LEAF, &entries);
    let verified = w.verify(entries, LEAF, &signature).unwrap();
    assert!(!verified.entries().is_empty());
    verified.approve(true).unwrap()
}
fn root() -> TempDir {
    let t = tempfile::tempdir().unwrap();
    fs::set_permissions(t.path(), fs::Permissions::from_mode(0o700)).unwrap();
    t
}
fn handle(path: &Path) -> PrivateRoot {
    PrivateRoot::from_handle(File::open(path).unwrap()).unwrap()
}
fn start(t: &TempDir, entries: Vec<Entry>) -> Receiver {
    Receiver::begin(handle(t.path()), approve(entries)).unwrap()
}
fn count(path: &Path) -> usize {
    fs::read_dir(path).unwrap().count()
}
#[test]
fn signed_batch_is_invisible_until_complete_and_zero_byte_valid() {
    let t = root();
    let cancel = AtomicBool::new(false);
    let body = vec![42u8; 200000];
    let mut r = start(&t, vec![entry("中文文件.bin", &body), entry("empty", b"")]);
    r.receive_next(body.as_slice(), &cancel).unwrap();
    assert!(!t.path().join("batch").exists());
    r.receive_next(b"".as_slice(), &cancel).unwrap();
    assert_eq!(r.commit("batch", &cancel).unwrap(), Commit::Published);
    assert_eq!(count(t.path()), 1);
    assert_eq!(fs::read(t.path().join("batch/中文文件.bin")).unwrap(), body);
    assert_eq!(fs::metadata(t.path().join("batch/empty")).unwrap().len(), 0);
    assert_eq!(
        fs::metadata(t.path().join("batch/中文文件.bin"))
            .unwrap()
            .permissions()
            .mode()
            & 0o777,
        0o600
    );
}
#[test]
fn invalid_manifest_names_duplicate_and_bounds() {
    for n in [
        "",
        "../bad",
        "/abs",
        "a/b",
        "a\\b",
        ".hidden",
        "\u{202e}evil",
        "a\0b",
    ] {
        assert_eq!(manifest_digest(&[entry(n, b"x")]), Err(Error::Manifest));
    }
    assert_eq!(
        manifest_digest(&[entry("a", b"x"), entry("a", b"y")]),
        Err(Error::Manifest)
    );
    assert_eq!(manifest_digest(&[]), Err(Error::Manifest));
    let oversize = Entry {
        name: "a".into(),
        size: u64::MAX,
        sha256: [0; 32],
    };
    assert_eq!(manifest_digest(&[oversize]), Err(Error::Manifest));
    let over_total = (0..3)
        .map(|i| Entry {
            name: format!("f{i}"),
            size: 8 * 1024 * 1024 * 1024,
            sha256: [0; 32],
        })
        .collect::<Vec<_>>();
    assert_eq!(manifest_digest(&over_total), Err(Error::Manifest));
    let too_many = (0..513)
        .map(|i| entry(&format!("f{i}"), b""))
        .collect::<Vec<_>>();
    assert_eq!(manifest_digest(&too_many), Err(Error::Manifest));
}
#[test]
fn signed_manifest_binds_contents_nonce_key_leaf_order_and_consent() {
    let k = key();
    let der = k.public_key_to_der().unwrap();
    let entries = vec![entry("a", b"a"), entry("b", b"b")];
    let w = ManifestWindow::begin(&der).unwrap();
    let signature = sig(&k, w.nonce(), LEAF, &entries);
    let verified = w.verify(entries.clone(), LEAF, &signature).unwrap();
    assert!(matches!(verified.approve(false), Err(Error::Consent)));
    let w = ManifestWindow::begin(&der).unwrap();
    assert!(matches!(
        w.verify(entries.clone(), LEAF, &signature),
        Err(Error::Authentication)
    ));
    for case in 0..6 {
        let w = ManifestWindow::begin(&der).unwrap();
        let outsider = key();
        let signature = sig(
            if case == 0 { &outsider } else { &k },
            w.nonce(),
            LEAF,
            &entries,
        );
        let mut changed = entries.clone();
        if case == 1 {
            changed[0].sha256 = sha256(b"changed")
        }
        if case == 2 {
            changed[0].name = "renamed".into()
        }
        if case == 3 {
            changed[0].size += 1
        }
        if case == 4 {
            changed.reverse()
        }
        let leaf = if case == 5 {
            b"other leaf".as_slice()
        } else {
            LEAF
        };
        assert!(matches!(
            w.verify(changed, leaf, &signature),
            Err(Error::Authentication)
        ));
    }
}
#[test]
fn wrong_hash_short_long_stream_aborts_batch_and_preserves_neighbors() {
    for (actual, want) in [
        (b"xx".as_slice(), Error::Digest),
        (b"x".as_slice(), Error::Size),
        (b"xxx".as_slice(), Error::Size),
    ] {
        let t = root();
        fs::write(t.path().join("unrelated"), b"keep").unwrap();
        let cancel = AtomicBool::new(false);
        let mut r = start(&t, vec![entry("a", b"ok"), entry("b", b"ok")]);
        r.receive_next(b"ok".as_slice(), &cancel).unwrap();
        assert_eq!(r.receive_next(actual, &cancel), Err(want));
        assert_eq!(count(t.path()), 1);
        assert_eq!(fs::read(t.path().join("unrelated")).unwrap(), b"keep");
        assert_eq!(r.commit("batch", &cancel), Err(Error::Failed));
    }
}
#[test]
fn incomplete_drop_and_explicit_abort_remove_owned_stage() {
    let t = root();
    let cancel = AtomicBool::new(false);
    let mut r = start(&t, vec![entry("a", b"a"), entry("b", b"b")]);
    r.receive_next(b"a".as_slice(), &cancel).unwrap();
    assert_eq!(r.commit("batch", &cancel), Err(Error::Incomplete));
    assert_eq!(count(t.path()), 0);
    let mut r = start(&t, vec![entry("a", b"a")]);
    r.abort();
    assert_eq!(count(t.path()), 0);
    assert_eq!(r.receive_next(b"a".as_slice(), &cancel), Err(Error::Failed));
    {
        let _r = start(&t, vec![entry("a", b"a")]);
    }
    assert_eq!(count(t.path()), 0);
}
struct CancelReader<'a> {
    cancel: &'a AtomicBool,
}
impl Read for CancelReader<'_> {
    fn read(&mut self, b: &mut [u8]) -> io::Result<usize> {
        b[0] = b'a';
        self.cancel.store(true, Ordering::Release);
        Ok(1)
    }
}
struct FailedReader;
impl Read for FailedReader {
    fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::other("synthetic read failure"))
    }
}
#[test]
fn cancellation_during_read_and_io_error_clean_up_only_session() {
    let t = root();
    let cancel = AtomicBool::new(false);
    let mut a = start(&t, vec![entry("a", b"a")]);
    let mut b = start(&t, vec![entry("b", b"b")]);
    assert_eq!(
        a.receive_next(CancelReader { cancel: &cancel }, &cancel),
        Err(Error::Cancelled)
    );
    assert_eq!(count(t.path()), 1);
    cancel.store(false, Ordering::Release);
    assert_eq!(b.receive_next(FailedReader, &cancel), Err(Error::Io));
    assert_eq!(count(t.path()), 0);
    let mut r = start(&t, vec![entry("a", b"a")]);
    r.receive_next(b"a".as_slice(), &cancel).unwrap();
    cancel.store(true, Ordering::Release);
    assert_eq!(r.commit("batch", &cancel), Err(Error::Cancelled));
    assert_eq!(count(t.path()), 0);
}
#[test]
fn collision_preserves_files_directories_and_symlinks() {
    let t = root();
    let cancel = AtomicBool::new(false);
    fs::write(t.path().join("file"), b"keep").unwrap();
    fs::create_dir(t.path().join("dir")).unwrap();
    symlink("file", t.path().join("link")).unwrap();
    for name in ["file", "dir", "link"] {
        let mut r = start(&t, vec![entry("a", b"a")]);
        r.receive_next(b"a".as_slice(), &cancel).unwrap();
        assert_eq!(r.commit(name, &cancel), Err(Error::Collision));
        assert_eq!(count(t.path()), 3);
    }
    assert_eq!(fs::read(t.path().join("file")).unwrap(), b"keep");
    assert_eq!(
        fs::read_link(t.path().join("link")).unwrap().to_str(),
        Some("file")
    );
}
#[test]
fn pinned_parent_handle_does_not_follow_path_replacement() {
    let t = root();
    let real = t.path().join("real");
    let moved = t.path().join("moved");
    fs::create_dir(&real).unwrap();
    fs::set_permissions(&real, fs::Permissions::from_mode(0o700)).unwrap();
    let cancel = AtomicBool::new(false);
    let mut r = Receiver::begin(handle(&real), approve(vec![entry("a", b"a")])).unwrap();
    fs::rename(&real, &moved).unwrap();
    symlink("other", &real).unwrap();
    fs::create_dir(t.path().join("other")).unwrap();
    r.receive_next(b"a".as_slice(), &cancel).unwrap();
    assert_eq!(r.commit("batch", &cancel).unwrap(), Commit::Published);
    assert_eq!(fs::read(moved.join("batch/a")).unwrap(), b"a");
    assert_eq!(count(&t.path().join("other")), 0);
}
#[test]
fn staging_leaf_link_attack_is_rejected_and_link_target_untouched() {
    let t = root();
    let cancel = AtomicBool::new(false);
    fs::write(t.path().join("unrelated"), b"keep").unwrap();
    let mut r = start(&t, vec![entry("a", b"a")]);
    let stage = fs::read_dir(t.path())
        .unwrap()
        .filter_map(Result::ok)
        .find(|x| x.file_name().to_string_lossy().starts_with(".ns01-stage-"))
        .unwrap()
        .path();
    symlink(t.path().join("unrelated"), stage.join("a")).unwrap();
    assert_eq!(r.receive_next(b"a".as_slice(), &cancel), Err(Error::Io));
    // Unexpected link not owned by transaction remains untouched.
    assert!(stage.join("a").symlink_metadata().unwrap().is_symlink());
    assert_eq!(fs::read(t.path().join("unrelated")).unwrap(), b"keep");
}
#[test]
fn public_root_and_invalid_batch_name_rejected() {
    let t = root();
    fs::set_permissions(t.path(), fs::Permissions::from_mode(0o755)).unwrap();
    assert!(matches!(
        PrivateRoot::from_handle(File::open(t.path()).unwrap()),
        Err(Error::Directory)
    ));
    fs::set_permissions(t.path(), fs::Permissions::from_mode(0o700)).unwrap();
    let cancel = AtomicBool::new(false);
    let mut r = start(&t, vec![entry("a", b"a")]);
    r.receive_next(b"a".as_slice(), &cancel).unwrap();
    assert_eq!(r.commit("../escaped", &cancel), Err(Error::Directory));
    assert_eq!(count(t.path()), 0);
}

#[test]
fn unexpected_staging_members_never_publish_or_delete() {
    let t = root();
    let cancel = AtomicBool::new(false);
    let mut r = start(&t, vec![entry("a", b"a")]);
    r.receive_next(b"a".as_slice(), &cancel).unwrap();
    let stage = fs::read_dir(t.path())
        .unwrap()
        .next()
        .unwrap()
        .unwrap()
        .path();
    fs::write(stage.join("foreign"), b"untouched").unwrap();
    assert_eq!(r.commit("batch", &cancel), Err(Error::Directory));
    assert!(!t.path().join("batch").exists());
    assert_eq!(fs::read(stage.join("foreign")).unwrap(), b"untouched");
    assert!(!stage.join("a").exists());
}
#[test]
fn duplicate_stream_aborts_without_overwriting() {
    let t = root();
    let cancel = AtomicBool::new(false);
    let mut r = start(&t, vec![entry("a", b"a")]);
    r.receive_next(b"a".as_slice(), &cancel).unwrap();
    assert_eq!(
        r.receive_next(b"b".as_slice(), &cancel),
        Err(Error::Duplicate)
    );
    assert_eq!(count(t.path()), 0);
}
