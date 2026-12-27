> **review5 更新**：下文 review3/4 安装及混用指令仅供历史复核，已失效。两机需匹配同一审查源码和清单。当前禁止启动，见 [独立审计与前置条件](../NATIVE-SHARE-ACCEPTANCE.md)。

# Independent single-base Wi-Fi Direct calibration (not approved or executed)

This is a validation design, **not a command to generate a certification marker**.
The review package intentionally cannot create one. It is not sufficient to
install it, claim that a driver supports P2P, or set a boolean in a JSON file.
The actual Honor path stays blocked until an independent supervised hardware
calibration has produced evidence and the operator separately approved its use.

## Hardware and authorization
- First establish physical proximity of the test host A and test host B. Online status does
  not imply proximity; if not nearby, use an equivalent dedicated test GO.
- Require distinct, disposable or explicitly relinquished test radio(s). A
  spare USB wireless adapter supported by nl80211 is preferable. On both
  machines require a local operator, stable alternative control, a saved
  exact original connection/route/DNS/VPN state, independent service watchdog,
  recovery procedure, and separately approved temporary interruption. No live
  use of the current single Intel PHY is permitted until its controlled
  calibration and independent recovery have succeeded.
- Begin on a wholly isolated namespace or equivalent sacrificial host with
  no route to normal networks. A namespace move of the sole production PHY
  is not a safe calibration shortcut: it changes the kernel device ownership
  model and an NM checkpoint alone cannot restore it. Require independently
  demonstrated return-to-host+same device+old UUID and fail-closed recovery
  before attempting that topology. Otherwise block and use a spare radio.
- test host B GO fixture: random short-lived DIRECT-xy SSID, randomly generated
  compliant WPA2 PSK, legitimate GO device/BSSID/frequency, private IPC only;
  no WPS/PBC, no secret command arguments, no SAVE_CONFIG, no forwarding,
  IPv6 RA, DHCP defaults/DNS or internet. If helper cannot guarantee these
  properties, do not start a GO. Fixture does not exchange user files.

## Ordered acceptance evidence, no secrets
1. Pin exact hardware and helper build: physical sysfs device and driver
   identity, kernel version, stock supplicant binary digest, nl80211
   capabilities, relevant firmware/driver package and current boot identity.
   Record an independently generated opaque run ID. Explicitly record what
   namespace/topology is tested; isolated-namespace results do not certify
   production host namespace recovery.
2. Attach a separate root-owned lifecycle/netlink observer before any
   mutation: initial exact PHY/ifindex/interface type/data interface census,
   independent NM baseline, and continuous relevant RTM_NEWLINK/DELLINK and
   IPv6 route/address events. Observer must detect creation of even a
   transient second data interface, not merely check the final count.
   Overflow/loss/monitor death = failure; no secret event payloads.
3. Use only the independent fixed private helper for the selected interface;
   confirm shared ownership released, base DOWN, per-interface IPv6 policy
   saved, disabled and read back before releasing the private daemon. Do not
   change all/default or global forwarding. Confirm exact controller-level
   p2p_no_group_iface=1 and update_config=0, random MAC modes disabled.
4. Join the owned fixture through known-PSK P2P group-client commands (no
   WPS) and require P2P-GROUP-STARTED client, actual iw P2P-client type,
   original ifindex, exact GO/BSSID/frequency and only original data netdev.
   Independently confirm no IPv6 address or route appeared and no other AP
   or original network was changed. No file/HTTPS connection is needed.
5. Separate new authorized sessions for normal completion, deliberate cancel,
   parent SIGKILL, helper SIGKILL, service timeout, rejected association,
   and failed precondition. Observer remains separate of both service and
   parent. Confirm precise private daemon/group/socket/temporary route
   cleanup before checkpoint expiry; original interface type, original MAC,
   two per-interface sysctl values, NM managed state/UUID/all baseline
   route/DNS/VPN properties exactly restored. Time bound must be measured,
   including worst cleanup latency; timeout or missing evidence = failure.
6. Only an independently reviewed measurement collector may eventually emit
   a root-owned immutable certification receipt bound to the measured
   identity and actual helper manifest, with positive evidence for each
   test, and date/boot/fingerprint provenance. No manual user-written marker,
   no accepting screenshots, mock tests or source as proof. No production
   cert-writing implementation is included in review2.

Hardware evidence for one peer/fixture is empirical, not a universal proof
that an arbitrary peer cannot induce new firmware interfaces. In live host
namespace use, unexpected new data interfaces are an unresolved IPv6 RA
race; without an isolation mechanism that prevents those interfaces from
affecting the production network (not just detecting them afterward), that
use must remain blocked even if calibration succeeds. A dedicated isolated
radio and verifiable handoff is therefore the preferred implementation path.
Actual Honor compatibility, TLS identity, transfer, installation/upgrade,
and nine taskbook acceptance items remain separate gates.

## Review-only executable components
`p2p_calibration_go.py` implements the genuine private stock control
transaction against a **verified separately owned isolated-radio lease**:
blank network list, update_config=0 confirmed, one autonomous nonpersistent
P2P_GROUP_ADD at one approved non-DFS 2.4 GHz channel, strict GO event parsing,
independent actual GO BSSID/SSID/frequency/role verification, no PSK in any
command, one private in-memory peer object, exact group remove and owned
daemon termination+verified cleanup. All tests use fake control, not hardware.
`p2p_calibration_evidence.py` separates observed isolated L2 capability from
production-host certification; loss, duplicate or missing case, restoration
failure or over-budget cleanup prevents success. Even a synthetic or future
isolated L2 success cannot create a host admission certificate.
`scripts/native-share-p2p-calibration.py` is an inert dry-run/preflight entry:
the real independent root-owned isolated radio lease, continuous netlink
observer and independently demonstrated safe PHY return remain unavailable.
It performs no mutation and rejects a preflight request with status 2.
The review2 DEB remains unchanged and excludes these unprivileged review-only
calibration modules. This is not a radio-start instruction.

A new `p2p_calibration_netlink.py` read-only independent observer subscribes to
kernel RTM link, IPv4/IPv6 address and route notifications before L2 mutation.
It detects even a temporary other-ifindex NEWLINK then DELLINK, original link
rename/deletion, any address/route event, unknown message, truncated datagram,
wrong sender, error/overrun or owner/deadline loss. It drains the queued events
before the final ACK and never emits raw event content. The measurement process
must be distinct from the parent/helper so their SIGKILL cannot kill this
observer; snapshot+subscription/actual process scheduling and kernel event
behavior still require real isolated hardware validation. Pure synthetic
netlink parser tests do not prove that observation works on the test host A PHY.

The separate `p2p_calibration_phy.py` transaction defines exact stock iw
namespace move and return vectors (confirmed local iw help accepts the
absolute pinned nsfs path), one original idle/unmanaged distinct spare
radio, two same-run root-owned pinned namespaces, independent return
watchdog registration/immutable journal **before** the first mutation,
host baseline recheck, exact owned-child stop, return verification and
fallback watchdog. A partial move failure still attempts exact return;
unverified recovery retains the namespace pins rather than guessing.
No shell, PID guessing, active NM radio or sole-radio fallback. It
intentionally does not execute the vectors until a separately installed
privileged adapter can pin nsfs identities, confirm the spare hardware and
prove process-supervision, return, and host isolation/recovery on real
hardware. Therefore the actual calibration CLI remains blocked. A full
working return adapter for a production PHY is not inferred from this plan.

## Review3: executable, bounded, separately consented host L2 measurement
This branch is awaiting Codex independent source review. The commands below document the future owner-operated test, not an approval to execute it.

The earlier strict isolation route remains the preferred path for any
production certification. **This new measurement mode explicitly accepts
uncertainty within one local, owner-operated L2 test**, and does not make
an isolation certificate. Never invoke the production entry with a fake
certificate. No Honor phone or arbitrary remote peer is accepted by this
workflow. The separate fixed `--measure-l2` root helper uses the existing
systemd unit, 80s runtime, stop / post-stop each 20s, scoped 150s NM checkpoint
and exact independent cleanup. The root package is review-only until
hardware acceptance. The new mode supplies no TCP FD, no transfer, no
DHCP/IP configuration. It temporarily disables IPv6 RA/IPv6 and IPv4
forwarding **only on the exact DOWN owned base**, journaling original
values for the independent stop-post. No global forwarding/default changes;
existing IPv4 ip_forward can be 1. An enslaved base (bridge/bond/team/VRF)
is rejected; no arbitrary detach. Wired carrier loss stops operation but
does not revoke known cleanup ownership. Foreign drift does revoke it.

Both operators must be the owner, physically present at two adjacent
machines in real GUI terminals with **each physically wired link active**
and its active NM UUID stable. This does not prove the remote assistant's
control route or VPN stays connected; do not rely on remote control during
the test. Save work; do not attempt if the active wired link is absent.
The program cannot guarantee a newly UP interface never briefly creates
IPv6 link-local/DAD/MLD before independent observation detects it. The
fixture itself starts no DHCP, RA, routing, cross-connect or file service;
we do not claim absence of other existing services or over-the-air
RA/DHCP packets. Kernel netlink observation checks effective L3 changes,
new/changed data interfaces, bridge attachment and observer loss, not
packet capture. A new data iface/default route/address/foreign change
invalidates the measurement; never turn the result into production
host isolation or real Honor acceptance.

After independent review and obtaining fresh owner approval, the intended
local terminal entry (from **the local reviewed source checkout**, never
sudo on source) would be:
- test host B: `/usr/bin/python3 -B scripts/native-share-p2p-calibration.py --preflight`
- test host A: same preflight. Both must return physical wired active, fixed
  installed review3 helper and local terminal; read-only.
- test host A client, first: `/usr/bin/python3 -B scripts/native-share-p2p-calibration.py --run-measurement --role client`
- test host B GO, second: same command with `--role GO`.
- Each confirms explicit risk once; client generates a public ephemeral
  X25519 invitation including its current Wi-Fi MAC; transfer only between
  the two owner's local terminals and physically compare the displayed
  invitation fingerprint before GO starts. GO's stock random WPA2
  passphrase never appears in argv/terminal/journal; private helper IPC
  hands it to its user process which encrypts using HKDF-SHA256 and
  AES-GCM with the client public key, transcript and fresh nonce.
  Transfer the encrypted response and compare its displayed fingerprint
  physically to verify the GO terminal; client decrypts in private memory.
  No secret file or automatic network/clipboard transfer. OS memory copies
  and swap remain possible. GO's 80s deadline begins before actual group
  start; after response appears transfer it promptly to client and approve
  ordinary system authorization. Do not extend deadlines if it expires.
- Both sides report only fixed L2/observer/rollback information. Require
  GO authorized-client observation, client actual same-base P2P-client,
  both independent observation results and both exact old network baseline
  restored; no automatic retry and no production certificate. First-time
  controlled L2 measurement is not the entire six-fault-case calibration.

If the test fails or a local terminal shows cleanup/rollback unverified:
leave wired connected and do not launch another attempt. Wait for the
bounded watchdog and 150s checkpoint plus at most 20s baseline verification;
this is an attempt, not a guarantee. Hardware/driver failure could require
manual recovery. On the same computer use the already printed exact
ROLLBACK_STATUS path with:
`/usr/bin/python3 -B scripts/native-share-p2p-calibration.py --verify-status '<that exact path>'`
This only compares the current network baseline and saved state; it does
not modify recovery state or prove independent stop-post. The exact
printed L2_HELPER_UNIT can be checked in the system's local service status
and its root-authenticated fixed journal messages `OWNED_CLEANUP_VERIFIED`
or `OWNED_CLEANUP_UNVERIFIED`. An independent measurement must distinguish
missing evidence from success. If the old Wi-Fi is not restored after the
helper exits, use the normal local GNOME network menu to choose the
original known Wi-Fi and individually restore the existing VPN if needed;
verify again. Do not delete unfamiliar interfaces, reset global sysctls,
restart shared daemon blindly or change routing policy. If unresolved,
keep local/wired control and report only fixed state to the project owner.

## Review4 exception: test host B GO only, physically operated without Ethernet

The test host A client stays on review3 with its physically wired link. Only the
test host B GO may use this distinct explicit experimental exception; it is not
a general unwired, client or production option. No other transport/data
path is changed. Before any real action the operator must freshly approve
the risk that test host B may completely lose Wi-Fi, Internet, VPN and remote
assistant connection. The local checkpoint and independent systemd
watchdog continue with no network. A hardware failure can still require
local recovery. Keep test host A's wired link and stay physically at test host B.
The test host B root helper independently verifies the exact IPC sender PID
using logind GetSessionByPID, same Unix UID, active local non-remote
seat0 user session and GUI/tty session; the caller must have a real local
TTY, no SSH. A mere active session of the same UID is not enough.
Loss of active session stops the operation, never prevents independent
scope-verified cleanup. If a graphical terminal runs in a user-manager
scope without an exact logind session mapping, reject rather than infer.
The owner may choose a physical active local text console and login,
provided the same exact PID-bound preflight then passes; do not use SSH.
No network-layer data or Honor peer admitted, no production certificate.

Only after the owner separately authorizes review4 install and risk, on
test host B alone use the locally verified review4 DEB (same dependency set as
review3; no online package update is needed for a fully installed set):
```sh
D="/absolute/path/to/reviewed-local-bundle"
sudo dpkg -i -- "$D/liquidsend-native-p2p-experimental_0.1.0~review4_all.deb"
/usr/bin/python3 -B "$D/LiquidSend-L2-review4-tools/scripts/native-share-p2p-calibration.py" --preflight --role GO --allow-unwired-go
```
The unwired GO preflight must show REVIEW_HELPER_INSTALLED=true,
LOCAL_TERMINAL=true and UNWIRED_GO_LOCAL_SEAT=true. WIRED_ACTIVE=false
is only accepted by this explicit GO option. No reboot or service
enablement is requested by this package (review-only root-owned files).
Then test host A uses its unchanged review3 client invitation; only test host B uses:
```sh
/usr/bin/python3 -B scripts/native-share-p2p-calibration.py --run-measurement --role GO --allow-unwired-go
```
The user must type the distinct phrase `确认断开GO无线`. Normal
system authorization and the same fingerprint/token flow remain.
Do not switch seats, log out, lock or sleep during the temporary interval.
The independent 80s unit and 150s checkpoint are unchanged, recovery
still needs verification and may not succeed; do not blindly retry.
