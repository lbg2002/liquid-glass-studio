"""Run under dbus-run-session with an isolated HOME and the built release binary."""
import dataclasses
import datetime
import json
import os
import socket
from pathlib import Path
import sys
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))


def run(base):
    os.environ.update(HOME=str(base), XDG_CONFIG_HOME=str(base / 'cfg'), XDG_CACHE_HOME=str(base / 'cache'))
    from gi.repository import GLib
    import transfer_service as service
    from localsend_client import LocalSendDevice
    assert service.settings()['mode'] == 'eco'
    service.remember('Phone', 'C' * 64)
    assert service.trusted()['Phone'] == 'C' * 64
    service.remember('Phone', None)
    assert not service.trusted()
    assert not service.running(), 'Use a private D-Bus session'
    dst = base / '接收'
    settings = dict(mode='smart', alias='测试', directory=str(dst))
    bus = service.Gio.bus_get_sync(service.Gio.BusType.SESSION, None)
    events = []
    watch = bus.signal_subscribe(service.BUS, service.BUS, None, service.PATH, None,
        service.Gio.DBusSignalFlags.NONE, lambda *args: events.append(args[4]))
    # A real occupied TCP endpoint must never be reported as a ready receiver.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(('0.0.0.0', 53317))
        occupied.listen()
        service.ensure(settings)
        snapshot = service.running()
        assert snapshot['mode'] == 'smart' and snapshot['online']
        assert not snapshot['tcp_ready'], snapshot
        assert snapshot['last_error'] == 'port_in_use', snapshot
        assert not service.call('Discover'), snapshot
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        snapshot = service.running()
        if snapshot and snapshot['tcp_ready'] and snapshot['udp_ready']:
            break
        time.sleep(.1)
    else:
        raise AssertionError(snapshot)
    assert snapshot['status'] == '正在监听', snapshot
    assert snapshot['build_revision'] == service.build_revision()
    assert service.call('Discover'), snapshot
    assert service.call('Resume')
    context = GLib.MainContext.default()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and 'NetworkReset' not in events:
        while context.pending():
            context.iteration(False)
        time.sleep(.02)
    assert 'NetworkReset' in events and 'Status' in events, events
    bus.signal_unsubscribe(watch)
    assert service.call('Discover')
    try:
        service.ensure(dict(settings, directory='relative'))
    except ValueError:
        pass
    else:
        raise AssertionError('relative path accepted')
    assert service.running()['tcp_ready']
    # Short process-only sample, not a battery or real desktop acceptance test.
    pid = service.Gio.bus_get_sync(service.Gio.BusType.SESSION, None).call_sync(
        'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
        'GetConnectionUnixProcessID', GLib.Variant('(s)', (service.BUS,)), None,
        service.Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    proc = Path('/proc') / str(pid)
    def cpu():
        return sum(map(int, (proc / 'stat').read_text().split()[13:15])) / os.sysconf('SC_CLK_TCK')
    start, ticks = time.monotonic(), cpu()
    time.sleep(5)
    pct = (cpu() - ticks) * 100 / (time.monotonic() - start)
    mem = next(v for v in (proc / 'smaps_rollup').read_text().splitlines() if v.startswith('Pss:'))
    print(f'TRANSFER_IDLE_SAMPLE 5s CPU={pct:.3f}% {mem}', flush=True)
    cfg = service.settings()
    peer = LocalSendDevice(cfg['fingerprint'], '环回', '127.0.0.1')
    path = base / '中文 test.txt'
    path.write_bytes(b'hello' * 65536)
    empty = base / 'empty'
    empty.touch()
    received = []
    cleanup = service.watch_received(received.extend)
    context = GLib.MainContext.default()

    def wait_for(condition):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            while context.pending():
                context.iteration(False)
            rows = service.running()['cards']
            result = condition(rows)
            if result:
                return result
            time.sleep(.05)
        raise AssertionError(rows)

    for answer, phase in [('reject', 'rejected'), ('accept', 'done')]:
        request = json.dumps(dict(device=dataclasses.asdict(peer), paths=[str(path), str(empty)]))
        job = service.call('Send', (request,))
        offer = wait_for(lambda rows: next((r for r in rows if r['phase'] == 'ask'), None))
        assert not service.call('Stop')
        if answer == 'accept':
            subprocess.run(['gjs', '-m', str(ROOT / 'tests/transfer_fixture.js'), offer['id']],
                           check=True, timeout=15)
        else:
            assert service.call('Respond', (offer['id'], answer))
        wait_for(lambda rows: any(r['id'] == job and r['phase'] == phase for r in rows))
        if answer == 'reject':
            assert not list(dst.iterdir())
    wait_for(lambda _: len(received) == 2)
    day = dst / datetime.date.today().isoformat()
    assert (day / path.name).read_bytes() == path.read_bytes()
    assert (day / empty.name).stat().st_size == 0
    assert set(received) == {str(day / path.name), str(day / empty.name)}
    assert not service.call('Respond', (offer['id'], 'open-path'))
    assert not service.call('Respond', (job, 'open-folder'))
    cleanup()
    # A source-only sender with no receiver binary can transfer over real TLS.
    import threading
    from localsend_client import LocalSendClient
    direct = base / '报告.pptx'
    direct.write_bytes(b'direct' * 30000)
    events = []
    sender = LocalSendClient(alias='direct', cache_dir=base / 'sender')
    thread = threading.Thread(target=service.send_direct, args=(
        sender, peer, [str(direct)], events.append, threading.Event(), None))
    thread.start()
    offer = wait_for(lambda rows: next((r for r in rows if r['phase'] == 'ask'), None))
    assert service.call('Respond', (offer['id'], 'accept'))
    thread.join(timeout=15)
    assert not thread.is_alive() and events[-1].phase == 'done', events
    assert (day / direct.name).read_bytes() == direct.read_bytes()
    assert service.enable_receiving().startswith('可接收')
    assert service.ensure(dict(settings, mode='off')) == '已关闭'
    assert not service.running()
    assert service.ensure(dict(settings, mode='eco')) == '按需发送'
    assert not service.running()
    assert service.ensure() == '按需发送'
    assert service.running()['status'] == '按需发送'
    assert not service.running()['tcp_ready'] and not service.running()['udp_ready']
    assert not service.call('Discover')
    assert not service.call('Resume')
    assert service.ensure(dict(settings, mode='off')) == '已关闭'
    print('TRANSFER_HTTPS_DBUS_OK')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as t:
        run(Path(t))
