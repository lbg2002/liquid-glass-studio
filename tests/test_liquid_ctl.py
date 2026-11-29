import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


CLI = Path(__file__).resolve().parents[1] / 'bin' / 'liquid-ctl'
MODULE = runpy.run_path(str(CLI))


class LiquidCtlTests(unittest.TestCase):
    def setUp(self):
        self.parser = MODULE['build_parser']()

    def test_push_payload(self):
        args = self.parser.parse_args(['push', 'sample', '--title', 'Hello', '--subtitle', 'Sub',
                                       '--body', 'Body', '--kind', 'alert', '--ttl', '12.5',
                                       '--accent', '#33aa00', '--progress', '0', '--icon', 'test'])
        self.assertEqual(args.app_id, 'sample')
        self.assertEqual(MODULE['build_payload'](args), {
            'kind': 'alert', 'title': 'Hello', 'subtitle': 'Sub', 'body': 'Body', 'ttlMs': 12500,
            'accentHex': '#33aa00', 'progress': 0, 'iconName': 'test',
        })

    def test_progress_and_timer_calculations(self):
        args = self.parser.parse_args(['progress', 'build', 'Compiling', '.5'])
        self.assertEqual(MODULE['build_payload'](args), {
            'kind': 'progress', 'title': 'Compiling', 'progress': .5, 'ttlMs': 12000,
        })
        args = self.parser.parse_args(['timer', 'tea', 'Tea', '30.125'])
        self.assertEqual(MODULE['build_payload'](args, now_ms=1700000000000), {
            'kind': 'timer', 'title': 'Tea', 'durationMs': 30125, 'ttlMs': 30125,
            'countdownEndMs': 1700000030125,
        })

    def test_rejects_invalid_arguments(self):
        for argv in (['progress', 'build', 'Compiling', '1.01'], ['timer', 'tea', 'Tea', 'nan'],
                     ['push', 'sample'], ['share', 'test', '--port', '65536']):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    self.parser.parse_args(argv)
                self.assertEqual(raised.exception.code, 2)

    def test_dbus_dispatch(self):
        main = MODULE['main']
        with patch.dict(main.__globals__, {'dbus_call': Mock(return_value=True)}):
            call = main.__globals__['dbus_call']
            self.assertEqual(main(['push', 'demo', '--title', '测试']), 0)
            bus, path, interface, method, app_id, payload = call.call_args.args
            self.assertEqual((bus, path, interface, method, app_id), (
                MODULE['ISLAND_BUS'], MODULE['ISLAND_PATH'], MODULE['ISLAND_INTERFACE'], 'UpsertActivity', 'demo',
            ))
            self.assertEqual(json.loads(payload)['title'], '测试')
            self.assertEqual(main(['clear', 'demo']), 0)
            self.assertEqual(call.call_args.args[-2:], ('ClearActivity', 'demo'))
            call.return_value = '{"enabled":true}'
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(main(['status']), 0)
            self.assertEqual(json.loads(output.getvalue()), {'enabled': True})
            self.assertEqual(call.call_args.args[-2:], (MODULE['STATUS_BUS'], 'GetRuntimeStatus'))

    def test_help(self):
        response = subprocess.run([CLI, '--help'], check=True, text=True, capture_output=True)
        for command in ('push', 'progress', 'timer', 'clear', 'status', 'share', 'hook-install', 'hook-uninstall'):
            self.assertIn(command, response.stdout)

    def test_share_serves_only_one_file(self):
        class FixtureConnection:
            def __init__(self, request):
                self.request = io.BytesIO(request)
                self.response = io.BytesIO()

            def makefile(self, *_args):
                return io.BytesIO()

            def settimeout(self, timeout):
                self_test.assertGreater(timeout, 0)

            def recv_into(self, buffer):
                return self.request.readinto(buffer)

            def sendall(self, data):
                self.response.write(data)

        class FixtureServer:
            server_address = ('192.0.2.2', 12345)
            server_port = 12345

            def __init__(self, _address, handler):
                self.handler = handler
                self.requests = 0

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                pass

            def handle_request(self):
                method, target, status = requests[self.requests]
                self.requests += 1
                if target is None:
                    target = output.getvalue().strip().split(f':{self.server_port}', 1)[1]
                connection = FixtureConnection(f'{method} {target} HTTP/1.0\r\n\r\n'.encode())
                self.handler(connection, ('192.0.2.3', 123), self)
                header, _, body = connection.response.getvalue().partition(b'\r\n\r\n')
                self_test.assertIn(status, header.splitlines()[0])
                if method == 'HEAD':
                    self_test.assertEqual(body, b'')
                elif status == b'200':
                    self_test.assertEqual(body, b'shared data')

        self_test = self
        output = io.StringIO()
        requests = [('GET', '/', b'404'), ('HEAD', None, b'200'), ('GET', None, b'200')]
        share = MODULE['share_file']
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(output):
            path = Path(folder) / 'file name.txt'
            path.write_bytes(b'shared data')
            with patch.dict(share.__globals__, {'lan_ip': lambda: '192.0.2.2'}), \
                    patch.object(MODULE['http'].server, 'HTTPServer', FixtureServer), \
                    patch.object(MODULE['shutil'], 'which', return_value=None):
                share(path, 0, 2)
        self.assertIn('file%20name.txt', output.getvalue())

    def test_hook_install_uninstall(self):
        with tempfile.TemporaryDirectory() as home:
            startup = {Path(home) / '.bashrc': b'export HELLO=world\n',
                       Path(home) / '.zshrc': b'# zsh configuration\r\n'}
            for path, content in startup.items():
                path.write_bytes(content)
                path.chmod(0o600)
            env = dict(os.environ, HOME=home)
            for command in ('hook-install', 'hook-install', 'hook-uninstall', 'hook-uninstall'):
                subprocess.run([sys.executable, CLI, command], env=env, check=True)
                for path, content in startup.items():
                    updated = path.read_bytes()
                    if command == 'hook-install':
                        self.assertTrue(updated.startswith(content))
                        self.assertEqual(updated.count(MODULE['HOOK_START'].encode()), 1)
                        self.assertIn(b'scripts/shell-hook.sh', updated)
                    else:
                        self.assertEqual(updated, content)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            (Path(home) / '.zshrc').unlink()
            subprocess.run([sys.executable, CLI, 'hook-install'], env=env, check=True)
            self.assertFalse((Path(home) / '.zshrc').exists())


if __name__ == '__main__':
    unittest.main()
