"""Session-bus client and opt-in settings for cross-device transfers."""
import fcntl
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from gi.repository import Gio, GLib

ROOT = Path(__file__).resolve().parents[1]
# The GNOME login helper uses python -I; resolve only this trusted checkout.
sys.path.insert(0, str(ROOT / 'app'))
BUS = 'io.github.lbg2002.LiquidTransfer'
PATH = '/' + BUS.replace('.', '/')
BASE = Path(GLib.get_user_config_dir()) / 'liquid-glass-studio' / 'transfer'
CONFIG = BASE / 'settings.json'


def settings():
    download = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home() / 'Downloads')
    data = dict(mode='eco', alias=socket.gethostname()[:48], directory=str(Path(download) / 'LiquidSend'))
    if CONFIG.exists():
        data.update(json.loads(CONFIG.read_text()))
    return data


def save(data):
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=BASE, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, CONFIG)


def call(method, args=(), timeout=2500):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    params = GLib.Variant('(' + 's' * len(args) + ')', args)
    return bus.call_sync(BUS, PATH, BUS, method, params, None,
                         Gio.DBusCallFlags.NO_AUTO_START, timeout, None).unpack()[0]


def running():
    try:
        return json.loads(call('Snapshot', timeout=800))
    except GLib.Error:
        return None


def ensure(replacement=None):
    # Called off the GTK main loop. Serialize changes across launcher and settings.
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / 'launch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = replacement or settings()
        active = running()
        if active and replacement is None:
            return active['status']
        binary = ROOT / 'libexec' / 'liquid-transfer'
        if data['mode'] == 'smart' or (data['mode'] == 'eco' and replacement is None):
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise RuntimeError('缺少可执行的接收服务，请升级完整安装包或先构建传输服务')
        if active:
            if not call('Stop'):
                raise RuntimeError('有文件正在传输，完成后再应用设置')
            for _ in range(30):
                time.sleep(.05)
                if not running():
                    break
            else:
                raise RuntimeError('旧服务仍在运行')
        if data['mode'] == 'off':
            save(data)
            return '已关闭'
        if data['mode'] == 'smart':
            if not Path(data['directory']).is_absolute():
                raise ValueError('请填写绝对路径')
            Path(data['directory']).mkdir(mode=0o700, parents=True, exist_ok=True)
        from localsend_client import _ensure_client_cert
        pair = _ensure_client_cert(BASE)
        if not pair:
            raise RuntimeError('无法创建 TLS 证书，请检查 openssl')
        data.update(zip(('cert', 'key', 'fingerprint'), pair))
        save(data)
        if replacement and data['mode'] == 'eco':
            return '按需发送'
        proc = subprocess.Popen([str(binary), str(ROOT), str(CONFIG)], start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                env=dict(os.environ, TOKIO_WORKER_THREADS='2'))
        for _ in range(60):
            time.sleep(.05)
            status = running()
            if status and (data['mode'] == 'eco' or status['status'] != '按需发送'):
                return status['status']
            if proc.poll() is not None:
                break
        raise RuntimeError('传输服务启动失败')


def trusted():
    try:
        data = json.loads((BASE / 'devices.json').read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(name, fingerprint):
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    devices = trusted()
    if fingerprint:
        devices[name] = fingerprint
    else:
        devices.pop(name, None)
    with tempfile.NamedTemporaryFile(mode='w', dir=BASE, delete=False) as f:
        json.dump(devices, f)
    os.replace(f.name, BASE / 'devices.json')


def preferences(group):
    from gi.repository import Adw, Gtk
    import threading
    modes = ('off', 'eco', 'smart')
    data = settings()
    mode = Adw.ComboRow(title='运行模式', model=Gtk.StringList.new(['完全关闭', '极致省电 · 仅发送', '智能待机 · 允许接收']))
    mode.set_selected(modes.index(data['mode']))
    alias = Adw.EntryRow(title='设备名称', text=data['alias'])
    directory = Adw.EntryRow(title='接收根目录 · 自动按日期分文件夹', text=data['directory'])
    row = Adw.ActionRow(title='接收前由灵动岛确认', subtitle='智能待机使用 TCP / UDP 53317，请先退出原版 LocalSend')
    button = Gtk.Button(label='应用', valign=Gtk.Align.CENTER)
    row.add_suffix(button)
    for child in (mode, alias, directory, row):
        group.add(child)

    if not os.access(ROOT / 'libexec/liquid-transfer', os.X_OK):
        build_row = Adw.ActionRow(title='构建传输服务', subtitle='源码安装需要 Rust、libssl-dev 和网络连接')
        build_button = Gtk.Button(label='构建', valign=Gtk.Align.CENTER)
        build_row.add_suffix(build_button)
        def build(_):
            build_button.set_sensitive(False)
            build_row.set_subtitle('正在构建…')
            def completed(ok):
                build_row.set_subtitle('构建完成，可以应用设置' if ok else '构建失败，请检查 Rust、网络及系统依赖')
                build_button.set_sensitive(not ok)
                return False
            def work():
                try:
                    ok = subprocess.run(['/bin/bash', str(ROOT / 'scripts/build-transfer.sh')], cwd=ROOT,
                                        timeout=900, check=False).returncode == 0
                except (OSError, subprocess.SubprocessError):
                    ok = False
                GLib.idle_add(completed, ok)
            threading.Thread(target=work, daemon=True).start()
        build_button.connect('clicked', build)
        group.add(build_row)

    def forget(button, device, child):
        remember(device, None)
        group.remove(child)

    for name, fp in trusted().items():
        child = Adw.ActionRow(title=GLib.markup_escape_text(name), subtitle='已记住证书 · ' + fp[:16])
        forget_btn = Gtk.Button(label='忘记', valign=Gtk.Align.CENTER)
        forget_btn.connect('clicked', forget, name, child)
        child.add_suffix(forget_btn)
        group.add(child)

    def finish(msg):
        row.set_subtitle(GLib.markup_escape_text(msg))
        button.set_sensitive(True)
        return False

    def apply(_):
        button.set_sensitive(False)
        changes = dict(mode=modes[mode.get_selected()], alias=alias.get_text().strip()[:48] or socket.gethostname(),
                       directory=os.path.expanduser(directory.get_text().strip()))
        def work():
            try:
                status = ensure(changes)
            except Exception as exc:
                status = str(exc)
            GLib.idle_add(finish, status)
        threading.Thread(target=work, daemon=True).start()
    button.connect('clicked', apply)


def island_online():
    try:
        return Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
            'NameHasOwner', GLib.Variant('(s)', (BUS + '.Island',)), None,
            Gio.DBusCallFlags.NONE, 250, None).unpack()[0]
    except GLib.Error:
        return False


def watch_received(callback):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error:
        return None
    pending = []
    timer = 0

    def flush():
        paths = pending[:]
        pending.clear()
        callback(paths)
        return False

    def received(_bus, _sender, _path, _iface, _name, params):
        nonlocal timer
        if not timer:
            timer = GLib.timeout_add(250, fetch)

    def fetch():
        nonlocal timer
        timer = 0
        bus.call(BUS, PATH, BUS, 'TakeReceived', None, None, Gio.DBusCallFlags.NO_AUTO_START,
                 2000, None, fetched)
        return False

    def fetched(conn, result):
        try:
            paths = conn.call_finish(result).unpack()[0]
        except GLib.Error:
            return
        pending.extend(p for p in paths if os.path.isabs(p) and os.path.isfile(p))
        if pending:
            flush()

    watch = bus.signal_subscribe(BUS, BUS, 'Received', PATH, None, Gio.DBusSignalFlags.NONE, received)
    fetch()

    def cleanup():
        bus.signal_unsubscribe(watch)
        if timer:
            GLib.source_remove(timer)
    return cleanup


if __name__ == '__main__':
    sys.path.insert(0, str(ROOT / 'app'))
    if settings()['mode'] == 'smart':
        ensure()
