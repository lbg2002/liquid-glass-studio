import http.server
import json
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'app'))

from localsend_client import (
    LocalSendClient,
    LocalSendDevice,
    collect_file_entries,
    parse_arp_table,
    parse_ip_addr_output,
)


class MockLocalSendServer:
    def __init__(self, reject: bool = False, require_pin: str = ''):
        self.reject = reject
        self.require_pin = require_pin
        self.received: dict[str, bytes] = {}
        self.cancelled_sessions: list[str] = []
        self._expected_files: dict[str, dict] = {}
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                if self.path == '/api/localsend/v2/info':
                    payload = json.dumps({
                        'alias': '我的 Mate 70 Pro',
                        'version': '2.1',
                        'deviceModel': 'HUAWEI Mate 70 Pro',
                        'deviceType': 'mobile',
                        'fingerprint': 'mock-mate70-fp',
                        'port': outer.port,
                        'protocol': 'http',
                    }).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                self.send_response(404)
                self.end_headers()

            def do_POST(self):  # noqa: N802
                parsed = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                length = int(self.headers.get('Content-Length', '0') or 0)
                body = self.rfile.read(length) if length > 0 else b''

                if parsed.path == '/api/localsend/v2/prepare-upload':
                    if outer.require_pin and qs.get('pin', [''])[0] != outer.require_pin:
                        self.send_response(401)
                        self.end_headers()
                        return
                    if outer.reject:
                        self.send_response(403)
                        self.end_headers()
                        return
                    req = json.loads(body.decode('utf-8'))
                    files = req.get('files') or {}
                    outer._expected_files = files
                    tokens = {fid: f'tok-{fid}' for fid in files}
                    reply = json.dumps({'sessionId': 'sess-123', 'files': tokens}).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(reply)))
                    self.end_headers()
                    self.wfile.write(reply)
                    return

                if parsed.path == '/api/localsend/v2/upload':
                    fid = qs.get('fileId', [''])[0]
                    outer.received[fid] = body
                    self.send_response(200)
                    self.end_headers()
                    return

                if parsed.path == '/api/localsend/v2/cancel':
                    outer.cancelled_sessions.append(qs.get('sessionId', [''])[0])
                    self.send_response(200)
                    self.end_headers()
                    return

                self.send_response(404)
                self.end_headers()

            def log_message(self, _fmt, *_args):
                return

        self._srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


class LocalSendClientTests(unittest.TestCase):
    def test_interface_and_arp_filtering(self):
        ip_out = '\n'.join([
            '1: lo    inet 127.0.0.1/8 scope host lo',
            '2: wlp2s0    inet 192.168.31.229/24 brd 192.168.31.255 scope global wlp2s0',
            '3: tailscale0    inet 100.69.112.62/32 scope global tailscale0',
            '4: br-524d465cefb5    inet 172.18.0.1/16 scope global br-524d465cefb5',
            '5: docker0    inet 172.17.0.1/16 scope global docker0',
            '10: FlClash    inet 198.18.0.1/30 scope global FlClash',
        ])
        lans, self_ips = parse_ip_addr_output(ip_out)
        self.assertEqual([(i, ip) for i, ip, _ in lans], [('wlp2s0', '192.168.31.229')])
        self.assertIn('198.18.0.1', self_ips)

        arp_out = '\n'.join([
            'IP address       HW type     Flags       HW address            Mask     Device',
            '192.168.31.96    0x1         0x2         b4:0e:de:f8:aa:e3     *        wlp2s0',
            '172.18.0.2       0x1         0x2         56:0f:a8:c7:f2:1b     *        br-524d465cefb5',
        ])
        self.assertEqual(parse_arp_table(arp_out, {'wlp2s0'}), ['192.168.31.96'])

    def test_sender_discovery_never_advertises_callback(self):
        client = LocalSendClient(alias='QA', fingerprint='qa-self')
        with patch.object(client, '_detect_lan_interfaces', return_value=([], {'127.0.0.1'})), \
             patch.object(client, '_read_arp_candidates', return_value=[]), \
             patch('localsend_client.socket.socket') as factory:
            import socket
            factory.return_value.recvfrom.side_effect = socket.timeout
            client.discover(lambda _: None, timeout_sec=0.5)
            factory.return_value.sendto.assert_not_called()
            factory.return_value.close.assert_called_once()

    def test_probe_only_requests_info(self):
        response = MagicMock()
        response.status = 200
        response.read.return_value = json.dumps({
            'fingerprint': 'peer', 'alias': 'Phone', 'port': 53317,
            'protocol': 'https'
        }).encode()
        with patch('localsend_client._make_connection') as connect:
            connect.return_value.getresponse.return_value = response
            client = LocalSendClient(alias='QA', fingerprint='qa-self')
            self.assertIsNotNone(client.probe_device('192.168.1.2'))
            connect.return_value.request.assert_called_once_with('GET', '/api/localsend/v2/info')

    def test_probe_and_send_with_percentage(self):
        srv = MockLocalSendServer()
        try:
            client = LocalSendClient(alias='TestUbuntu', fingerprint='self-fp')
            dev = client.probe_device('127.0.0.1', srv.port)
            self.assertIsNotNone(dev)
            self.assertEqual(dev.alias, '我的 Mate 70 Pro')
            self.assertEqual(dev.device_type, 'mobile')

            with tempfile.TemporaryDirectory() as td:
                p1 = Path(td) / 'photo.bin'
                p2 = Path(td) / 'sub' / 'doc.txt'
                p2.parent.mkdir()
                payload1 = b'A' * (180 * 1024)
                payload2 = b'hello localsend flow'
                p1.write_bytes(payload1)
                p2.write_bytes(payload2)

                entries = collect_file_entries([str(p1), str(p2.parent)])
                self.assertEqual(len(entries), 2)

                events = []
                ok = client.send_files(dev, [str(p1), str(p2.parent)], events.append)
                self.assertTrue(ok)
                self.assertEqual(events[0].phase, 'waiting_accept')
                self.assertEqual(events[-1].phase, 'done')
                self.assertAlmostEqual(events[-1].percent, 100.0)
                upload_pcts = [e.percent for e in events if e.phase == 'uploading']
                self.assertTrue(len(upload_pcts) >= 2)
                self.assertEqual(upload_pcts, sorted(upload_pcts))
                self.assertEqual(sum(len(v) for v in srv.received.values()), len(payload1) + len(payload2))
        finally:
            srv.close()

    def test_reject_and_pin(self):
        srv = MockLocalSendServer(reject=True)
        try:
            client = LocalSendClient(fingerprint='self-fp')
            dev = LocalSendDevice('mock-fp', 'Phone', '127.0.0.1', srv.port, 'http', 'mobile')
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / 'a.txt'
                f.write_text('hi', encoding='utf-8')
                events = []
                ok = client.send_files(dev, [str(f)], events.append)
                self.assertFalse(ok)
                self.assertEqual(events[-1].phase, 'rejected')
        finally:
            srv.close()

        pin_srv = MockLocalSendServer(require_pin='1234')
        try:
            client = LocalSendClient(fingerprint='self-fp')
            dev = LocalSendDevice('mock-fp', 'Phone', '127.0.0.1', pin_srv.port, 'http', 'mobile')
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / 'b.txt'
                f.write_text('pin ok', encoding='utf-8')
                events = []
                self.assertFalse(client.send_files(dev, [str(f)], events.append))
                self.assertTrue(events[-1].pin_required)
                events2 = []
                self.assertTrue(client.send_files(dev, [str(f)], events2.append, pin='1234'))
                self.assertEqual(events2[-1].phase, 'done')
        finally:
            pin_srv.close()


if __name__ == '__main__':
    unittest.main()
