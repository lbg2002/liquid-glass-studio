# Reverse sender data-plane prototype (NS-01)

Status: **offline only**. The candidate does not bind a listening socket, discover or advertise a real device, create a Wi-Fi Direct group, initiate BLE requests, or share any real user file. The existing reverse direction is not a real Honor send acceptance. Keep production gates closed.

## Source and interoperability boundary

Pinned public evidence:

- CatShare `034a52b67fd1a5834c9cb3de2656dc244f3c3b3b`, `app/src/main/java/moe/reimu/catshare/services/P2pSenderService.kt` (WSS `/websocket`, version negotiation and sendRequest actions, status acknowledgement, HTTPS `/download?taskId=…`, ZIP `index/basename`).
- cattysend `c0b2c757279c051c8f1ecc408462ac5a2d53dd8b`, `crates/cattysend-core/src/transfer/protocol.rs` and `sender_server.rs` (action/ack grammar and metadata aliases). Its insecure/example listener behavior is not reused.

`p2p-rust/src/native_send.rs` uses authentic TLS and RFC6455 WSS on caller-supplied streams, one certificate/key and one short-lived session, fixed version/metadata response, one 256-bit random task token, strictly validated HTTPS GET, exactly one ZIP entry from a user-selected immutable snapshot. Client status is distinctly **peer reported success**, not independent proof of remote publication. Existing receiver provides independent exact file SHA-256 and atomic publication in a simulated local round trip. No extra dependency or production network path is added.

**Security boundary:** The public reference does not provide TLS client authentication. The sender requires an independently authenticated isolated transport that authorizes BOTH exact stream capabilities and explicit local file/peer consent, and recipient-side independent pin confirmation. An arbitrary IP, name, MAC or proximity claim is not authentication. The test supplies private AF_UNIX socket pairs with known synthetic endpoints; the caller-supplied verifier interface does not itself establish a real peer's identity. The caller must enforce deadline-bounded I/O and tear down on shutdown/cancel. No listener or real-phone adapter is shipped in this component. Never pass unconditional success verifiers on live sockets.

Actual pairing/selected-peer outgoing BLE client role, exact receiver GATT dialect, local GO setup and restricted listener ownership, phone association, independent pin/identity policy and remote receipt remain open. The direct group-owner direction is distinct from prior phone->computer STA/client attempts. User's system-native phone receive and send are not accepted by this simulation; neither LocalSend nor CatShare results substitute.

## Validation

Run `cargo test --offline` in `p2p-rust` using cached dependencies. Independent sender suite exercises real TLS and WSS+HTTPS over separate private UnixStream pairs: exact known fixture roundtrip through the existing Rust receiver, local SHA and publish, explicit rejection, bad local manifest/name/MIME/hash, cancellation, mismatched certificate, unauthorized/one-shot streams, wrong task token, premature success, and source mutation after snapshot. No network/radio/protected system operations.

## Public-reference outbound GATT preflight and protected-stream contract

The public reference sender reads `DeviceInfo {state,key,mac,catShare?}` (service 9955, STATUS 9954), then writes an encrypted P2pInfo on 9953 with response. `outbound_reference.rs` matches only exact known reference fields, validates state=0 and P-256 SPKI, creates one ephemeral sender key and encrypts SSID/PSK/MAC using the public ECDH/AES-256-CTR reference (known fixed IV, not AEAD). This cryptography by itself supplies **no authentication**. The encoder is only for explicitly approved known reference dialect and independently authenticated encrypted selected LE connection; temporary GO is independently validated and rechecked. No fallback on missing/empty/invalid key, unknown fields, or unknown Honor recipient. A one-shot window requires the current independently authenticated STATUS read; the public reference has no nonce or signature, so cross-session reuse/replay of a remote public key is not independently detected. Zeroizing allocations are best effort, not a claim of complete memory erasure.

`outbound_gatt_mock.py` connects ONLY to a `Gio.TestDBus` private bus. It never connects or scans Bluetooth devices, does not call the real system bus and has no real launcher. The fixture chooses one already mock-paired/resolved selected path, binds exact BlueZ owner/service/characteristic object paths, performs STATUS ReadValue and one P2P WriteValue(type=request), rechecks independent mock link and GO ownership immediately before each phase. Tests exercise an actual private GDBus call path with the actual Rust reference codec binary (fixed synthetic GO credentials), loss of mock owner/link/GO, duplicate characteristic, unknown status and replay; Rust verifies real crypto roundtrip using the existing decoder. `outbound_transport.rs` defines per-session coherent evidence requirements for two distinct accepted TLS streams and rejects mixed session/peer/interface, unbound sockets or lease loss. It ships no real listener and cannot authenticate an actual stream by itself.

BlueZ 5.85 evidence: `src/gatt-client.c:841–861 characteristic_get_flags` only exposes remote characteristic and extended property bits, not current authenticated security level. `src/shared/gatt-client.c:3713–3726` has internal get/set-security via ATT, not an exposed Device1/GattCharacteristic1 proof. Paired/Connected/ServicesResolved and remote `Flags` therefore cannot independently authorize a real credential write. A future live implementation must obtain verified authenticated encrypted connection evidence from a trusted BlueZ/kernel-owning path, tied to the same selected current LE connection, and establish true GO ownership with restricted per-peer listener, no default/DNS modification. The paired-link authorization/evidence is not provided by this mock.

Minimal next user-assisted reverse diagnostic (only if separately authorized): put Magic6 in its native receive/visibility mode, select the already paired exact device once, verify that service and characteristics exist, perform one STATUS **read only**. No group setup, file, P2P write or raw field output. Emit only fixed enum (`InvalidOrUnknown`, `NotReady`, `EmptyOrAbsentKey`, `UnrecognizedKey`, `KnownReferenceCandidate`), capability booleans, and whether independent current authenticated LE evidence exists; no MAC, key, SSID, password, unknown names, or raw contents. A plausible `KnownReferenceCandidate` is not proof of Honor recipient compatibility. If the link security level cannot be independently observed or the receiver dialect is unknown, stop there; do not guess an Honor G7 plaintext P2P write based on earlier *phone sender* observations. The real GO+download path remains blocked until these facts are independently established. No additional phone software, cloud, or account is needed for this diagnostic design.

Mock integration command after building locally with cached dependencies:

```sh
cargo build --offline --manifest-path p2p-rust/Cargo.toml --bin ns01-outbound-fixture
NS01_OUTBOUND_FIXTURE_BIN="$PWD/p2p-rust/target/debug/ns01-outbound-fixture" /usr/bin/python3 -m unittest -v test_outbound_gatt_mock
```

The fixture binary accepts only the explicit synthetic-only switch and supplies fixed synthetic GO fields. It is not a real Bluetooth CLI or reusable credential handoff. Do not package for production.

### Executable read-only receiver diagnostic (not run on real phone)

`/usr/bin/python3 scripts/native-share-receiver-status.py` is a dry-run with no radio or system-bus action. To prepare the separately authorized local owner test, build the anonymous classifier with cached Rust dependencies and ensure the chosen binary is owner-owned, regular and not group/other writable (local builds with collaborative umask may need `chmod go-w` on this diagnostic artifact only):

```sh
cd docs/ns-review/p2p-rust
cargo build --offline --bin ns01-receiver-status
chmod go-w target/debug/ns01-receiver-status
cd ../../..
/usr/bin/python3 scripts/native-share-receiver-status.py --run-local-read-only --classifier "$PWD/docs/ns-review/p2p-rust/target/debug/ns01-receiver-status"
```

The live option requires an active local graphical session/terminal (no SSH), exact user-selected already paired device and explicit owner confirmation. Only one STATUS ReadValue is allowed, no retries. No raw values written, saved or printed: output is limited to shape, known schema, ready, public-key format and MAC-shape validity; authentication level remains `UNVERIFIED`; outbound write remains `BLOCKED`. Local device aliases are only shown for human selection, not returned as report fields. Process-only core protection is required before any data read. No scan, Pair, Trust, `WriteValue`, Wi-Fi or file transfer.

If the selected device already has a connection, the probe does not connect/disconnect it. BlueZ 5.85 `Device1.Connect` can connect all auto-connectable profiles, and `Disconnect` can disconnect all profiles; for non-trusted LE devices, it can also disable incoming connections. Therefore this narrow diagnostic offers its own connection only after separate approval of currently idle use, initially disconnected, already trusted and random-address LE-only device. Public/dual-mode devices must first be connected through normal desktop UI by the owner; the probe then leaves that connection alone. This restriction avoids changing ordinary profiles or preferred bearer. A failed/ambiguous Connect is not ownership proof, and the probe never blindly disconnects in that case; it reports unverified connection cleanup. BlueZ D-Bus lacks a per-caller exclusive connection lease, so a user must not start another use of this selected device during the brief owned test. No broader devices touched. An actual phone read still requires fresh user authorization, not implied by offline validation.

Private fake BlueZ validation:

```sh
cd docs/ns-review
NS01_RECEIVER_STATUS_BIN="$PWD/p2p-rust/target/debug/ns01-receiver-status" /usr/bin/python3 -m unittest -v test_receiver_status_probe
```

This invokes actual GDBus methods against a private mock: preexisting connection untouched, owned LE-only connection read and cleanup, unapproved/public/dual-mode/unknown/duplicate status rejection, ambiguous Connect never disconnected, no P2P write. The real probe is not compatible-transfer proof.
