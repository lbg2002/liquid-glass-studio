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
import threading

from gi.repository import Gio, GLib

ROOT = Path(__file__).resolve().parents[1]
# The GNOME login helper uses python -I; resolve only this trusted checkout.
sys.path.insert(0, str(ROOT / 'sdk'))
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


class ComponentUnavailable(RuntimeError):
    """The local receiver cannot be used, before any Send request."""


def build_revision():
    """Validate the installed component off the GTK thread."""
    binary = ROOT / 'libexec/liquid-transfer'
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ComponentUnavailable('缺少接收服务，请安装完整包或构建传输服务')
    try:
        revision = binary.with_suffix('.rev').read_text().strip()
        if (ROOT / '.git').exists():
            head = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'],
                                           timeout=3, text=True).strip()
            if head != revision:
                raise ComponentUnavailable('传输服务与源码版本不一致，请重新构建')
        if not revision or revision == 'unknown':
            raise ComponentUnavailable('传输服务版本未知，请重新构建')
        return revision
    except (OSError, subprocess.SubprocessError) as exc:
        raise ComponentUnavailable('无法核对传输服务版本，请重新构建') from exc


def repair_component():
    """Explicit user operation only. Never start a build from discovery/login."""
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / 'repair.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('正在修复接收服务，请稍候') from None
        try:
            return build_revision()
        except ComponentUnavailable:
            pass
        if not (ROOT / 'transfer/Cargo.toml').is_file() or (ROOT / '.liquid-files.json').exists():
            raise RuntimeError('完整包组件缺失，请重新安装完整包')
        if (ROOT / '.git').exists():
            import tarfile
            from liquid_island.maintenance import latest_release
            from liquid_island.update_package import repair_git_service
            def read_head():
                return subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'],
                                               timeout=3, text=True).strip()
            try:
                repair_git_service(ROOT, latest_release(), read_head)
                return build_revision()
            except (RuntimeError, OSError, ValueError, KeyError, tarfile.TarError, subprocess.SubprocessError):
                pass  # Offline or development checkout: retain the local source build.
        try:
            subprocess.run(['/bin/bash', str(ROOT / 'scripts/build-transfer.sh')],
                           cwd=ROOT, timeout=900, check=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError('修复失败，请安装完整包，或检查 Cargo、libssl-dev 和网络') from exc
        return build_revision()


def enable_receiving():
    data = settings()
    revision = repair_component()
    if data != settings():
        raise RuntimeError('设置已变化，请重新确认')
    snapshot = running()
    if not (data['mode'] == 'smart' and snapshot and snapshot.get('mode') == 'smart'
            and snapshot.get('build_revision') == revision
            and snapshot.get('tcp_ready') and snapshot.get('udp_ready')):
        ensure(dict(data, mode='smart'))
        snapshot = running()
    if snapshot and snapshot.get('tcp_ready') and snapshot.get('udp_ready'):
        call('Discover')
    return status_text(settings(), snapshot)


def send_direct(client, device, paths, progress, stop, pin):
    # Only used before handing a job to D-Bus. Never replay an ambiguous Send.
    if settings()['mode'] not in ('eco', 'smart') or device.protocol != 'https':
        raise RuntimeError('仅支持已开启的 HTTPS 流转')
    if not client._cert_pair:
        raise RuntimeError('无法创建 TLS 证书，请检查 openssl')
    if stop.is_set():
        from localsend_client import TransferProgress
        progress(TransferProgress('cancelled', 0, 0, 0, message='已取消'))
        return
    client.send_files(device, paths, progress, stop, pin)


def ensure(replacement=None):
    # Called off the GTK main loop. Serialize changes across launcher and settings.
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / 'launch.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = replacement or settings()
        active = running()
        if data['mode'] not in ('off', 'eco', 'smart'):
            raise ValueError('未知传输模式')
        revision = None
        if data['mode'] == 'smart' or (data['mode'] == 'eco' and replacement is None):
            revision = build_revision()
        if active and replacement is None:
            if active.get('mode') != data['mode'] or active.get('build_revision') != revision:
                raise ComponentUnavailable('运行中的服务版本或模式不一致，请重新应用设置')
            return active['status']
        binary = ROOT / 'libexec' / 'liquid-transfer'
        # Validate before stopping a healthy receiver.
        if data['mode'] == 'smart':
            if not Path(data['directory']).is_absolute():
                raise ValueError('请填写绝对路径')
            Path(data['directory']).mkdir(mode=0o700, parents=True, exist_ok=True)
        if data['mode'] != 'off':
            from localsend_client import _ensure_client_cert
            pair = _ensure_client_cert(BASE)
            if not pair:
                raise RuntimeError('无法创建 TLS 证书，请检查 openssl')
            data.update(zip(('cert', 'key', 'fingerprint'), pair))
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
        save(data)
        if replacement and data['mode'] == 'eco':
            return '按需发送'
        proc = subprocess.Popen([str(binary), str(ROOT), str(CONFIG)], start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                env=dict(os.environ, TOKIO_WORKER_THREADS='2'))
        for _ in range(60):
            time.sleep(.05)
            status = running()
            if status and status.get('mode') == data['mode']:
                if status.get('build_revision') != revision:
                    raise RuntimeError('运行中的传输服务版本不一致，请重新构建并应用设置')
                if data['mode'] == 'eco' or (status.get('tcp_ready') and status.get('udp_ready')) or status.get('last_error'):
                    return status['status']
            if proc.poll() is not None:
                break
        raise RuntimeError('传输服务启动失败或尚未就绪，请检查状态后重试')


def discover(on_device, stop_event, timeout_sec=5.5):
    """Bounded subscription on the worker's private GLib context; no extra UDP socket."""
    ensure()
    snapshot = running()
    if not snapshot or not snapshot.get('tcp_ready') or not snapshot.get('udp_ready'):
        raise RuntimeError('自动发现不可用，请手动输入 IP 或检查接收服务状态')
    context = GLib.MainContext.new()
    context.push_thread_default()
    bus = None
    subscription = None
    timer = None
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        def received(_bus, _sender, _path, _iface, _name, params):
            if not stop_event.is_set():
                try:
                    on_device(json.loads(params.unpack()[0]))
                except (ValueError, TypeError):
                    pass
        subscription = bus.signal_subscribe(BUS, BUS, 'Device', PATH, None,
                                             Gio.DBusSignalFlags.NONE, received)
        if not call('Discover'):
            raise RuntimeError('发现服务未就绪，请手动输入 IP')
        loop = GLib.MainLoop.new(context, False)
        deadline = time.monotonic() + timeout_sec
        def check(*_args):
            if stop_event.is_set() or time.monotonic() >= deadline:
                loop.quit()
                return GLib.SOURCE_REMOVE
            return GLib.SOURCE_CONTINUE
        timer = GLib.timeout_source_new(100)
        timer.set_callback(check)
        timer.attach(context)
        if not stop_event.is_set():
            loop.run()
    finally:
        if timer is not None:
            timer.destroy()
        if bus is not None and subscription is not None:
            bus.signal_unsubscribe(subscription)
        context.pop_thread_default()


def status_text(data, snapshot):
    if data['mode'] == 'off':
        return '已关闭'
    if data['mode'] == 'eco':
        return '仅发送'
    if not snapshot or snapshot.get('mode') != 'smart':
        return '接收不可用 · 服务未启动或版本不一致'
    errors = {'port_in_use': '端口被占用', 'no_interface': '没有可用局域网接口',
              'certificate': 'TLS 证书异常', 'permission_denied': '权限不足',
              'tcp_bind': 'TCP 绑定失败', 'tcp_accept': 'TCP 监听中断',
              'route_socket': '无法监测网络变化', 'udp_bind': 'UDP 绑定失败', 'udp_receive': 'UDP 发现中断'}
    reason = errors.get(snapshot.get('last_error'), '')
    state = ('可接收' if snapshot.get('udp_ready') else '发现受限 · 可通过 IP 接收') if snapshot.get('tcp_ready') else '接收不可用'
    return f'{state} · 53317' + (f' · {reason}' if reason else '')


def watch_status(widget, callback):
    """Observe only visible surfaces. Never activate the service to read its state."""
    generation = 0
    cleanup = []
    pending = 0

    def refresh(*_):
        nonlocal pending, generation
        generation += 1
        if not pending:
            pending = GLib.timeout_add(100, read)

    def read():
        nonlocal pending
        pending = 0
        token = generation

        def deliver(text, rebuild):
            if token == generation and widget.get_mapped():
                callback(text, rebuild)
            return False

        def work():
            rebuild = False
            try:
                data = settings()
                snap = running()
                msg = status_text(data, snap)
                try:
                    revision = build_revision()
                except RuntimeError as error:
                    rebuild = True
                    if data['mode'] == 'smart':
                        msg = str(error)
                else:
                    if snap and (snap.get('build_revision') != revision or snap.get('mode') != data['mode']):
                        msg = '运行版本或模式不一致，请重新应用设置'
            except Exception as exc:
                msg = str(exc)
            GLib.idle_add(deliver, msg, rebuild)
        threading.Thread(target=work, daemon=True).start()
        return False

    def mapped(*_):
        refresh()
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            sub = bus.signal_subscribe(BUS, BUS, 'Status', PATH, None, Gio.DBusSignalFlags.NONE, refresh)
            cleanup.append(lambda: bus.signal_unsubscribe(sub))
            owner = Gio.bus_watch_name_on_connection(bus, BUS, Gio.BusNameWatcherFlags.NONE, refresh, refresh)
            cleanup.append(lambda: Gio.bus_unwatch_name(owner))
            monitor = Gio.File.new_for_path(str(CONFIG)).monitor_file(Gio.FileMonitorFlags.NONE, None)
            monitor.connect('changed', refresh)
            cleanup.append(monitor.cancel)
        except GLib.Error:
            pass

    def unmapped(*_):
        nonlocal pending, generation
        generation += 1
        while cleanup:
            cleanup.pop()()
        if pending:
            GLib.source_remove(pending)
            pending = 0

    widget.connect('map', mapped)
    widget.connect('unmap', unmapped)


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
    modes = ('off', 'eco', 'smart')
    data = settings()
    mode = Adw.ComboRow(title='运行模式', model=Gtk.StringList.new(['完全关闭', '极致省电 · 仅发送', '智能待机 · 允许接收']))
    mode.set_selected(modes.index(data['mode']))
    alias = Adw.EntryRow(title='设备名称', text=data['alias'])
    directory = Adw.EntryRow(title='接收根目录 · 自动按日期分文件夹', text=data['directory'])
    row = Adw.ActionRow(title='接收前由灵动岛确认', subtitle='正在检查服务状态…')
    button = Gtk.Button(label='应用', valign=Gtk.Align.CENTER)
    row.add_suffix(button)
    for child in (mode, alias, directory, row):
        group.add(child)

    build_row = Adw.ActionRow(title='修复传输服务', visible=False, subtitle='优先校验并安装同版本组件，开发版可从源码构建')
    build_button = Gtk.Button(label='修复', valign=Gtk.Align.CENTER)
    build_row.add_suffix(build_button)
    def build(_):
        build_button.set_sensitive(False)
        build_row.set_subtitle('正在修复…')
        def completed(ok):
            build_row.set_subtitle('修复完成，可以应用设置' if ok else '修复失败，请检查网络或安装完整包')
            build_button.set_sensitive(not ok)
            return False
        def work():
            try:
                repair_component()
                ok = True
            except RuntimeError:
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
                ensure(changes)
                status = status_text(settings(), running())
            except Exception as exc:
                status = str(exc)
            GLib.idle_add(finish, status)
        threading.Thread(target=work, daemon=True).start()
    button.connect('clicked', apply)
    def display(message, rebuild):
        if button.get_sensitive():
            row.set_subtitle(GLib.markup_escape_text(message))
        if build_button.get_sensitive():
            build_row.set_visible(rebuild)
    watch_status(row, display)


def watch_received(callback):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    except GLib.Error:
        return None
    pending = []
    timer = 0
    closed = False

    def flush():
        paths = pending[:]
        pending.clear()
        callback(paths)
        return False

    def received(_bus, _sender, _path, _iface, _name, params):
        nonlocal timer
        if not closed and not timer:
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
        if closed:
            return
        pending.extend(p for p in paths if os.path.isabs(p) and os.path.isfile(p))
        if pending:
            flush()

    watch = bus.signal_subscribe(BUS, BUS, 'Received', PATH, None, Gio.DBusSignalFlags.NONE, received)
    fetch()

    def cleanup():
        nonlocal closed
        closed = True
        bus.signal_unsubscribe(watch)
        if timer:
            GLib.source_remove(timer)
    return cleanup


if __name__ == '__main__':
    if sys.argv[1:] == ['--enable-receive']:
        print(enable_receiving())
    elif settings()['mode'] == 'smart':
        ensure()
