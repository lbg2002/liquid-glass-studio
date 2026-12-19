"""Pure-Python LocalSend Protocol v2.1/v2.2 client with mTLS & multi-channel LAN discovery."""

from __future__ import annotations

import hashlib
import http.client
import http.server
import ipaddress
import json
import mimetypes
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

MULTICAST_GROUP = '224.0.0.167'
DEFAULT_PORT = 53317
PROTOCOL_VERSION = '2.1'
CHUNK_SIZE = 65536

_VIRTUAL_IFACE_PREFIXES = (
    'lo', 'docker', 'br-', 'veth', 'virbr', 'flclash', 'clash',
    'tun', 'utun', 'tap', 'tailscale', 'wg', 'zt', 'mihomo',
)


@dataclass
class LocalSendDevice:
    fingerprint: str
    alias: str
    ip: str
    port: int = DEFAULT_PORT
    protocol: str = 'https'
    device_type: str = 'desktop'
    device_model: str = ''
    version: str = PROTOCOL_VERSION


@dataclass
class TransferProgress:
    phase: str  # 'preparing' | 'waiting_accept' | 'uploading' | 'done' | 'rejected' | 'cancelled' | 'error'
    percent: float
    sent_bytes: int
    total_bytes: int
    current_file: str = ''
    file_index: int = 0
    file_count: int = 0
    speed_bps: float = 0.0
    message: str = ''
    pin_required: bool = False


def _is_virtual_iface(iface: str) -> bool:
    low = (iface or '').strip().lower()
    return not low or any(low.startswith(p) for p in _VIRTUAL_IFACE_PREFIXES)


def parse_ip_addr_output(text: str) -> tuple[list[tuple[str, str, ipaddress.IPv4Network]], set[str]]:
    """Parse `ip -4 -o addr show` output into active LAN (iface, ip, net) and all local IPs."""
    lans: list[tuple[str, str, ipaddress.IPv4Network]] = []
    self_ips: set[str] = set()
    for line in (text or '').splitlines():
        m = re.match(r'^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)', line.strip())
        if not m:
            continue
        iface, ip_str, prefix_str = m.group(1), m.group(2), int(m.group(3))
        self_ips.add(ip_str)
        if _is_virtual_iface(iface) or prefix_str >= 32:
            continue
        try:
            iface_ip = ipaddress.IPv4Interface(f'{ip_str}/{prefix_str}')
        except ValueError:
            continue
        if iface_ip.ip.is_loopback or iface_ip.ip.is_link_local:
            continue
        net = iface_ip.network
        if net.num_addresses > 1024:
            net = ipaddress.IPv4Interface(f'{ip_str}/24').network
        lans.append((iface, ip_str, net))
    return lans, self_ips


def parse_arp_table(text: str, valid_ifaces: Optional[set[str]] = None) -> list[str]:
    """Extract candidate neighbor IPv4s from `/proc/net/arp` or `ip -4 neigh show`."""
    ips: list[str] = []
    seen: set[str] = set()
    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line or line.startswith('IP address'):
            continue
        parts = line.split()
        ip_str = parts[0]
        if not re.match(r'^\d+\.\d+\.\d+\.\d+$', ip_str):
            continue
        iface = ''
        if 'dev' in parts:
            idx = parts.index('dev')
            if idx + 1 < len(parts):
                iface = parts[idx + 1]
        elif len(parts) >= 6:
            iface = parts[-1]
        if _is_virtual_iface(iface):
            continue
        if valid_ifaces is not None and iface and iface not in valid_ifaces:
            continue
        if ip_str not in seen:
            seen.add(ip_str)
            ips.append(ip_str)
    return ips


def _cert_sha256_fingerprint(cert_path: Path) -> str:
    pem = cert_path.read_text(encoding='utf-8')
    der = ssl.PEM_cert_to_DER_cert(pem)
    return hashlib.sha256(der).hexdigest().upper()


def _ensure_client_cert(cache_dir: Optional[Path] = None) -> Optional[tuple[str, str, str]]:
    """Ensure a cached EC self-signed mTLS client cert exists for LocalSend v2.1+."""
    base = cache_dir or (Path.home() / '.cache' / 'liquid-glass-studio')
    cert_path = base / 'localsend_cert.pem'
    key_path = base / 'localsend_key.pem'
    try:
        if cert_path.is_file() and key_path.is_file():
            fp = _cert_sha256_fingerprint(cert_path)
            return str(cert_path), str(key_path), fp
        base.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                'openssl', 'req', '-x509',
                '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
                '-keyout', str(key_path), '-out', str(cert_path),
                '-days', '3650', '-nodes', '-subj', '/CN=LiquidShell',
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        os.chmod(key_path, 0o600)
        os.chmod(cert_path, 0o644)
        fp = _cert_sha256_fingerprint(cert_path)
        return str(cert_path), str(key_path), fp
    except Exception:
        return None


def _insecure_ssl_context(cert_pair: Optional[tuple[str, str]] = None) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    if cert_pair is not None:
        try:
            ctx.load_cert_chain(certfile=cert_pair[0], keyfile=cert_pair[1])
        except Exception:
            pass
    return ctx


def _make_connection(
    ip: str,
    port: int,
    protocol: str,
    timeout: float = 10.0,
    cert_pair: Optional[tuple[str, str]] = None,
):
    if protocol == 'https':
        return http.client.HTTPSConnection(
            ip, port, timeout=timeout, context=_insecure_ssl_context(cert_pair)
        )
    return http.client.HTTPConnection(ip, port, timeout=timeout)


def _tcp_port_open(ip: str, port: int, timeout: float = 0.35) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        return sock.connect_ex((ip, int(port))) == 0
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except Exception:
            pass


def collect_file_entries(paths: list[str]) -> list[dict]:
    """Expand files/directories into LocalSend file metadata descriptors."""
    entries: list[dict] = []
    seen_paths: set[str] = set()
    for raw in paths:
        if not raw or '\x00' in str(raw):
            continue
        p = Path(str(raw))
        if not p.exists():
            continue
        if p.is_file():
            rp = os.path.realpath(p)
            if rp in seen_paths:
                continue
            seen_paths.add(rp)
            try:
                size = p.stat().st_size
            except OSError:
                continue
            mime, _ = mimetypes.guess_type(p.name)
            entries.append({
                'id': uuid.uuid4().hex[:12],
                'path': rp,
                'fileName': p.name,
                'size': size,
                'fileType': mime or 'application/octet-stream',
            })
        elif p.is_dir():
            root_name = p.name
            for dirpath, _dirnames, filenames in os.walk(p, followlinks=False):
                for fn in sorted(filenames):
                    fp = Path(dirpath) / fn
                    if fp.is_symlink() or not fp.is_file():
                        continue
                    rp = os.path.realpath(fp)
                    if rp in seen_paths:
                        continue
                    seen_paths.add(rp)
                    try:
                        size = fp.stat().st_size
                        rel = os.path.relpath(fp, p)
                    except OSError:
                        continue
                    mime, _ = mimetypes.guess_type(fp.name)
                    entries.append({
                        'id': uuid.uuid4().hex[:12],
                        'path': rp,
                        'fileName': f'{root_name}/{rel}'.replace(os.sep, '/'),
                        'size': size,
                        'fileType': mime or 'application/octet-stream',
                    })
    return entries


def format_transfer_speed(bps: float) -> str:
    if bps <= 0:
        return ''
    if bps < 1024:
        return f'{bps:.0f} B/s'
    if bps < 1024 * 1024:
        return f'{bps / 1024:.1f} KB/s'
    return f'{bps / (1024 * 1024):.1f} MB/s'


class LocalSendClient:
    def __init__(
        self,
        alias: Optional[str] = None,
        fingerprint: Optional[str] = None,
        cache_dir: Optional[Path] = None,
    ):
        self.alias = (alias or socket.gethostname() or 'Liquid Shell').strip()[:48]
        cert_info = _ensure_client_cert(cache_dir)
        self._cert_pair: Optional[tuple[str, str]] = (cert_info[0], cert_info[1]) if cert_info else None
        self.fingerprint = fingerprint or (cert_info[2] if cert_info else uuid.uuid4().hex.upper())

    def _announcement_payload(self, port: int, protocol: str = 'https', announce: bool = True) -> dict:
        return {
            'alias': self.alias,
            'version': PROTOCOL_VERSION,
            'deviceModel': 'Linux Desktop',
            'deviceType': 'desktop',
            'fingerprint': self.fingerprint,
            'port': int(port),
            'protocol': protocol,
            'download': False,
            'announce': announce,
        }

    def _parse_device(self, data: dict, fallback_ip: str) -> Optional[LocalSendDevice]:
        if not isinstance(data, dict):
            return None
        fp = str(data.get('fingerprint') or '').strip()
        if not fp or fp == self.fingerprint:
            return None
        alias = str(data.get('alias') or data.get('deviceModel') or fallback_ip).strip()
        alias = ''.join(c for c in alias if c.isprintable())[:48] or fallback_ip
        if len(fp) > 128 or not fp.isprintable():
            return None
        try:
            port = int(data.get('port') or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        if port <= 0 or port > 65535:
            port = DEFAULT_PORT
        proto = str(data.get('protocol') or 'https').lower()
        if proto not in ('http', 'https'):
            proto = 'https'
        return LocalSendDevice(
            fingerprint=fp,
            alias=alias,
            ip=str(fallback_ip),
            port=port,
            protocol=proto,
            device_type=str(data.get('deviceType') or 'desktop').lower(),
            device_model=str(data.get('deviceModel') or '').strip(),
            version=str(data.get('version') or PROTOCOL_VERSION),
        )

    def probe_device(self, ip: str, port: int = DEFAULT_PORT, timeout: float = 2.0) -> Optional[LocalSendDevice]:
        ip = str(ip or '').strip()
        if not ip:
            return None
        reg_body = json.dumps(self._announcement_payload(DEFAULT_PORT, 'https', False)).encode('utf-8')
        for proto in ('https', 'http'):
            # LocalSend v2.1+ responds to POST /register (requires mTLS cert on HTTPS).
            conn = None
            try:
                conn = _make_connection(ip, int(port), proto, timeout=timeout, cert_pair=self._cert_pair)
                conn.request('POST', '/api/localsend/v2/register', body=reg_body,
                             headers={'Content-Type': 'application/json'})
                resp = conn.getresponse()
                body = resp.read(65536)
                if resp.status == 200:
                    data = json.loads(body.decode('utf-8', 'replace'))
                    dev = self._parse_device(data, ip)
                    if dev is not None:
                        dev.protocol = proto
                        dev.port = int(port)
                        return dev
            except Exception:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

            # Fallback to GET /info for compatibility with older peers / test mocks.
            conn2 = None
            try:
                conn2 = _make_connection(ip, int(port), proto, timeout=timeout, cert_pair=self._cert_pair)
                conn2.request('GET', '/api/localsend/v2/info')
                resp2 = conn2.getresponse()
                body2 = resp2.read(65536)
                if resp2.status == 200:
                    data2 = json.loads(body2.decode('utf-8', 'replace'))
                    dev2 = self._parse_device(data2, ip)
                    if dev2 is not None:
                        dev2.protocol = proto
                        dev2.port = int(port)
                        return dev2
            except Exception:
                continue
            finally:
                if conn2 is not None:
                    try:
                        conn2.close()
                    except Exception:
                        pass
        return None

    @staticmethod
    def _detect_lan_interfaces() -> tuple[list[tuple[str, str, ipaddress.IPv4Network]], set[str]]:
        try:
            proc = subprocess.run(
                ['ip', '-4', '-o', 'addr', 'show'],
                capture_output=True, text=True, timeout=1.5,
            )
            if proc.returncode == 0:
                return parse_ip_addr_output(proc.stdout)
        except Exception:
            pass
        return [], {'127.0.0.1'}

    @staticmethod
    def _read_arp_candidates(valid_ifaces: set[str]) -> list[str]:
        candidates: list[str] = []
        seen: set[str] = set()
        arp_text = (
            Path('/proc/net/arp').read_text(encoding='utf-8', errors='ignore')
            if Path('/proc/net/arp').is_file() else ''
        )
        for ip_str in parse_arp_table(arp_text, valid_ifaces):
            if ip_str not in seen:
                seen.add(ip_str)
                candidates.append(ip_str)
        return candidates

    def discover(
        self,
        on_device: Callable[[LocalSendDevice], None],
        stop_event: Optional[threading.Event] = None,
        timeout_sec: float = 5.0,
    ) -> list[LocalSendDevice]:
        """Discover nearby LocalSend devices via ARP/LAN HTTPS probe + per-interface UDP multicast."""
        stop_event = stop_event or threading.Event()
        found: dict[str, LocalSendDevice] = {}
        probed_ips: set[str] = set()
        lock = threading.Lock()

        def record(dev: Optional[LocalSendDevice]):
            if dev is None:
                return
            with lock:
                prev = found.get(dev.fingerprint)
                if prev is not None and prev.ip == dev.ip and prev.port == dev.port and prev.alias == dev.alias:
                    return
                found[dev.fingerprint] = dev
            on_device(dev)

        lans, self_ips = self._detect_lan_interfaces()
        valid_ifaces = {iface for iface, _, _ in lans}

        def probe_if_open(ip_str: str):
            if stop_event.is_set() or ip_str in self_ips:
                return
            with lock:
                if ip_str in probed_ips:
                    return
                probed_ips.add(ip_str)
            if _tcp_port_open(ip_str, DEFAULT_PORT, timeout=0.35):
                dev = self.probe_device(ip_str, DEFAULT_PORT, timeout=1.8)
                record(dev)

        # Channel 1 & 2: Known neighbors only. Never enumerate a subnet.
        scan_done = threading.Event()

        def run_lan_scan():
            try:
                arp_ips = self._read_arp_candidates(valid_ifaces)
                ordered = arp_ips[:32]
                if not ordered or stop_event.is_set():
                    return
                with ThreadPoolExecutor(max_workers=min(6, max(4, len(ordered)))) as pool:
                    futures = [pool.submit(probe_if_open, ip_s) for ip_s in ordered]
                    for fut in futures:
                        if stop_event.is_set():
                            break
                        try:
                            fut.result(timeout=2.5)
                        except Exception:
                            pass
            finally:
                scan_done.set()

        scan_thread = threading.Thread(target=run_lan_scan, daemon=True)
        scan_thread.start()

        # Channel 3: Temporary HTTP register + per-interface UDP multicast announcement.
        client_ref = self

        class _RegisterHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                if self.path.split('?')[0] != '/api/localsend/v2/register':
                    self.send_response(404)
                    self.end_headers()
                    return
                try:
                    length = min(65536, int(self.headers.get('Content-Length', '0') or 0))
                    raw = self.rfile.read(length) if length > 0 else b'{}'
                    data = json.loads(raw.decode('utf-8', 'replace'))
                    dev = client_ref._parse_device(data, self.client_address[0])
                    record(dev)
                    reply = json.dumps(client_ref._announcement_payload(reg_port, 'http', False)).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(reply)))
                    self.end_headers()
                    self.wfile.write(reply)
                except Exception:
                    self.send_response(400)
                    self.end_headers()

            def log_message(self, _fmt, *_args):
                return

        server = None
        reg_port = DEFAULT_PORT
        try:
            server = http.server.ThreadingHTTPServer(('0.0.0.0', 0), _RegisterHandler)
            server.daemon_threads = True
            server.timeout = 0.25
            reg_port = server.server_address[1]
            threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.2}, daemon=True).start()
        except Exception:
            server = None

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, 'SO_REUSEPORT'):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        sock.settimeout(0.25)

        try:
            sock.bind(('', DEFAULT_PORT))
        except OSError:
            try:
                sock.bind(('', 0))
            except OSError:
                pass

        lan_ips = [lip for _, lip, _ in lans] or ['0.0.0.0']
        for lip in lan_ips:
            try:
                mreq = socket.inet_aton(MULTICAST_GROUP) + socket.inet_aton(lip)
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError:
                pass

        announce_bytes = json.dumps(self._announcement_payload(reg_port, 'http', True)).encode('utf-8')
        deadline = time.monotonic() + max(0.5, float(timeout_sec))
        next_announce = 0.0

        try:
            while not stop_event.is_set() and time.monotonic() < deadline:
                now = time.monotonic()
                if now >= next_announce:
                    for lip in lan_ips:
                        try:
                            if lip != '0.0.0.0':
                                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(lip))
                            sock.sendto(announce_bytes, (MULTICAST_GROUP, DEFAULT_PORT))
                        except OSError:
                            pass
                    next_announce = now + 1.2

                try:
                    raw, addr = sock.recvfrom(65536)
                except socket.timeout:
                    if scan_done.is_set() and found and (time.monotonic() + 1.5 > deadline):
                        break
                    continue
                except OSError:
                    break
                try:
                    payload = json.loads(raw.decode('utf-8', 'replace'))
                    dev = self._parse_device(payload, addr[0])
                    record(dev)
                    if dev is not None and payload.get('announce'):
                        threading.Thread(
                            target=self._reply_register,
                            args=(dev, reg_port),
                            daemon=True,
                        ).start()
                except Exception:
                    continue
        finally:
            try:
                sock.close()
            except Exception:
                pass
            if server is not None:
                try:
                    server.shutdown()
                    server.server_close()
                except Exception:
                    pass
            scan_thread.join(timeout=0.5)

        return list(found.values())

    def _reply_register(self, dev: LocalSendDevice, reg_port: int) -> None:
        conn = None
        try:
            conn = _make_connection(dev.ip, dev.port, dev.protocol, timeout=1.5, cert_pair=self._cert_pair)
            body = json.dumps(self._announcement_payload(reg_port, 'http', False)).encode('utf-8')
            conn.request('POST', '/api/localsend/v2/register', body=body, headers={'Content-Type': 'application/json'})
            conn.getresponse().read(4096)
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    @staticmethod
    def _verify_peer(conn, device):
        if device.protocol != 'https':
            return
        conn.connect()
        actual = hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
        if actual != device.fingerprint.lower().replace(':', ''):
            conn.close()
            raise ssl.SSLError('设备证书指纹已变化，请重新发现并核对设备')

    def send_files(
        self,
        device: LocalSendDevice,
        paths: list[str],
        on_progress: Callable[[TransferProgress], None],
        cancel_event: Optional[threading.Event] = None,
        pin: Optional[str] = None,
    ) -> bool:
        cancel_event = cancel_event or threading.Event()
        entries = collect_file_entries(paths)
        if not entries:
            on_progress(TransferProgress('error', 0.0, 0, 0, message='没有可发送的有效文件'))
            return False

        total_bytes = sum(int(e['size']) for e in entries)
        file_count = len(entries)
        on_progress(TransferProgress(
            phase='waiting_accept',
            percent=0.0,
            sent_bytes=0,
            total_bytes=total_bytes,
            current_file=entries[0]['fileName'],
            file_index=0,
            file_count=file_count,
            message=f'正在向 {device.alias} 请求发送 {file_count} 项…',
        ))

        files_map = {
            e['id']: {
                'id': e['id'],
                'fileName': e['fileName'],
                'size': e['size'],
                'fileType': e['fileType'],
            }
            for e in entries
        }
        prep_body = json.dumps({
            'info': self._announcement_payload(DEFAULT_PORT, 'https', False),
            'files': files_map,
        }).encode('utf-8')

        prep_path = '/api/localsend/v2/prepare-upload'
        if pin:
            prep_path += '?' + urllib.parse.urlencode({'pin': str(pin)})

        conn = None
        session_id = ''
        tokens: dict[str, str] = {}
        try:
            conn = _make_connection(
                device.ip, device.port, device.protocol, timeout=90.0, cert_pair=self._cert_pair
            )
            self._verify_peer(conn, device)
            conn.request('POST', prep_path, body=prep_body, headers={'Content-Type': 'application/json'})
            resp = conn.getresponse()
            raw = resp.read(262144)
            if resp.status == 204:
                on_progress(TransferProgress('done', 100.0, total_bytes, total_bytes, file_count=file_count, message='对方已接收'))
                return True
            if resp.status == 401:
                on_progress(TransferProgress('error', 0.0, 0, total_bytes, message='对方需要 PIN 码验证', pin_required=True))
                return False
            if resp.status == 403:
                on_progress(TransferProgress('rejected', 0.0, 0, total_bytes, message='对方拒绝了接收请求'))
                return False
            if resp.status == 409:
                on_progress(TransferProgress('error', 0.0, 0, total_bytes, message='对方正在处理其他传输，请稍后再试'))
                return False
            if resp.status != 200:
                on_progress(TransferProgress('error', 0.0, 0, total_bytes, message=f'握手失败（HTTP {resp.status}）'))
                return False
            prep_data = json.loads(raw.decode('utf-8', 'replace'))
            session_id = str(prep_data.get('sessionId') or '')
            tokens = prep_data.get('files') or {}
        except Exception as exc:
            on_progress(TransferProgress('error', 0.0, 0, total_bytes, message=f'无法连接设备：{exc}'))
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        if cancel_event.is_set():
            self._send_cancel(device, session_id)
            on_progress(TransferProgress('cancelled', 0.0, 0, total_bytes, message='已取消发送'))
            return False

        accepted = [e for e in entries if e['id'] in tokens]
        if not accepted:
            on_progress(TransferProgress('done', 100.0, total_bytes, total_bytes, file_count=file_count, message='对方未选择需要传输的文件'))
            return True

        upload_total = sum(int(e['size']) for e in accepted)
        sent_total = 0
        start_ts = time.monotonic()
        last_emit = 0.0

        def emit_upload(idx: int, name: str, force: bool = False):
            nonlocal last_emit
            now = time.monotonic()
            if not force and (now - last_emit) < 0.05:
                return
            last_emit = now
            pct = 100.0 if upload_total <= 0 else min(100.0, (sent_total * 100.0) / upload_total)
            elapsed = max(0.05, now - start_ts)
            speed = sent_total / elapsed
            on_progress(TransferProgress(
                phase='uploading',
                percent=pct,
                sent_bytes=sent_total,
                total_bytes=upload_total,
                current_file=name,
                file_index=idx + 1,
                file_count=len(accepted),
                speed_bps=speed,
                message=f'正在流转 {pct:.0f}% · {format_transfer_speed(speed)}',
            ))

        for idx, entry in enumerate(accepted):
            if cancel_event.is_set():
                self._send_cancel(device, session_id)
                pct = 0.0 if upload_total <= 0 else min(99.9, sent_total * 100.0 / upload_total)
                on_progress(TransferProgress('cancelled', pct, sent_total, upload_total, message='传输已取消'))
                return False

            token = str(tokens[entry['id']])
            size = int(entry['size'])
            q = urllib.parse.urlencode({
                'sessionId': session_id,
                'fileId': entry['id'],
                'token': token,
            })
            upload_path = f'/api/localsend/v2/upload?{q}'
            uconn = None
            try:
                uconn = _make_connection(
                    device.ip, device.port, device.protocol, timeout=30.0, cert_pair=self._cert_pair
                )
                self._verify_peer(uconn, device)
                uconn.putrequest('POST', upload_path)
                uconn.putheader('Content-Type', entry['fileType'])
                uconn.putheader('Content-Length', str(size))
                uconn.endheaders()

                emit_upload(idx, entry['fileName'], force=True)
                with open(entry['path'], 'rb') as fp:
                    while True:
                        if cancel_event.is_set():
                            raise InterruptedError('cancelled')
                        chunk = fp.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        uconn.send(chunk)
                        sent_total += len(chunk)
                        emit_upload(idx, entry['fileName'], force=False)

                emit_upload(idx, entry['fileName'], force=True)
                uresp = uconn.getresponse()
                uresp.read(4096)
                if uresp.status not in (200, 204):
                    on_progress(TransferProgress('error', 0.0, sent_total, upload_total,
                                                 message=f'上传失败（HTTP {uresp.status}）'))
                    return False
            except InterruptedError:
                self._send_cancel(device, session_id)
                pct = 0.0 if upload_total <= 0 else min(99.9, sent_total * 100.0 / upload_total)
                on_progress(TransferProgress('cancelled', pct, sent_total, upload_total, message='传输已取消'))
                return False
            except Exception as exc:
                on_progress(TransferProgress('error', 0.0, sent_total, upload_total, message=f'传输中断：{exc}'))
                return False
            finally:
                if uconn is not None:
                    try:
                        uconn.close()
                    except Exception:
                        pass

        elapsed = max(0.05, time.monotonic() - start_ts)
        on_progress(TransferProgress(
            phase='done',
            percent=100.0,
            sent_bytes=upload_total,
            total_bytes=upload_total,
            current_file=accepted[-1]['fileName'],
            file_index=len(accepted),
            file_count=len(accepted),
            speed_bps=upload_total / elapsed,
            message=f'流转完成 · 100%（{len(accepted)} 项）',
        ))
        return True

    def _send_cancel(self, device: LocalSendDevice, session_id: str) -> None:
        if not session_id:
            return
        conn = None
        try:
            conn = _make_connection(
                device.ip, device.port, device.protocol, timeout=2.0, cert_pair=self._cert_pair
            )
            q = urllib.parse.urlencode({'sessionId': session_id})
            self._verify_peer(conn, device)
            conn.request('POST', f'/api/localsend/v2/cancel?{q}')
            conn.getresponse().read(1024)
        except Exception:
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
