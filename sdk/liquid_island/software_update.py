"""Desktop-only update flow. Release notes remain untrusted plain text."""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import select
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .integrations import atomic, dump, read
from .maintenance import Maintenance, UUID, latest_release, version
from .monitor import AgentMonitor
from .policy import PolicyError, component_lock
from .update_package import (SERVICE, download, exchange, extract, install_service,
                             package, verify_inventory)


def changelog(body):
    # Format typical GitHub release notes without rendering remote HTML or URLs.
    lines = []
    for raw in (body or '')[:24000].splitlines():
        line = raw.strip()
        if re.match(r'^#{1,6}\s*(安装|升级方式|验证|验收|已知限制|下载|校验|Installation|Checksums)', line, re.I):
            if lines:
                break
            continue
        if not line or line.startswith(('<!--', '~~~', chr(96) * 3)):
            continue
        line = re.sub(r'!?\[([^]]*)\]\([^)]*\)', r'\1', line)
        line = re.sub(r'^#{1,6}\s*', '', line).replace('**', '').replace(chr(96), '')
        line = re.sub(r'^[-*+]\s+', '•  ', line)
        line = ''.join(c for c in line if c.isprintable() or c.isspace()).strip()
        if line and line not in ('本次更新', '更新内容', '使用变化'):
            lines.append(line)
    return '\n\n'.join(lines)[:12000] or '此版本未提供更新说明。'


def identity(release):
    # Changing the reviewed notes, release or package requires a new confirmation.
    fields = [release['tag_name'], release.get('id'), release.get('body'),
              release.get('target_commitish'), package(release)]
    return hashlib.sha256(dump(fields)).hexdigest()


def check(manager):
    current = manager.current_version()
    release = latest_release()
    if not release or version(release['tag_name']) <= version(current):
        return None
    return dict(tag=release['tag_name'], notes=changelog(release.get('body')),
                size=package(release)[2], token=identity(release))


def message(error):
    reason = str(error)
    if isinstance(error, PolicyError) and re.search('[一-龥]', reason):
        return reason
    if any(word in reason for word in ('Close ', 'component', 'MCP')):
        return '请先结束传输并关闭中转站、智能体或浏览器联动，再重试。'
    if 'Local changes' in reason or 'Checkout changed' in reason:
        return '检测到本地修改，已停止更新。请先保存并提交修改。'
    if 'gnome-extensions' in reason:
        return '无法切换桌面扩展，请在 GNOME 桌面会话中重试。'
    if 'GitHub' in reason or 'git' in reason or isinstance(error, (ConnectionError, TimeoutError)):
        return '暂时无法获取更新，请检查网络后重试。'
    if isinstance(error, OSError) and error.errno == 28:
        return '磁盘可用空间不足，请清理后重试。'
    return '无法完成更新，请检查安装目录和网络连接后重试。'


def launch(manager, offer):
    return subprocess.Popen(['/usr/bin/python3', '-I', '-B', str(manager.root/'app/update_worker.py'),
                             offer['tag'], offer['token']], cwd=manager.root,
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True, text=True)


def wait_for_exit(stream):
    ready, _, _ = select.select([stream], [], [], 30)
    if not ready or stream.read(1) != b'':
        raise PolicyError('设置窗口未退出，已暂停安装。')


def pause_receiver(manager):
    """Only ask this checkout's idle receiver to exit. Never terminate a process."""
    from gi.repository import Gio, GLib
    import transfer_service as service
    snapshot = service.running()
    if not snapshot:
        return False
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    pid = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
                        'org.freedesktop.DBus', 'GetConnectionUnixProcessID',
                        GLib.Variant('(s)', (service.BUS,)), None,
                        Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    if Path(f'/proc/{pid}/exe').resolve() != manager.root / SERVICE:
        return False
    if not service.call('Stop'):
        raise PolicyError('有文件正在传输，请在传输完成后重试。')
    for _ in range(40):
        if not Path(f'/proc/{pid}').exists() or not service.running():
            return snapshot.get('mode') == 'smart'
        time.sleep(.05)
    raise PolicyError('传输服务正在退出，请稍后重试。')


def install(manager, staged, new, scratch):
    if AgentMonitor(manager.store).sessions():
        raise PolicyError('Close running local MCP hosts first')
    ctl = ['gnome-extensions']
    enabled = UUID in manager._run(ctl + ['list', '--enabled']).splitlines()
    restart = pause_receiver(manager)
    restored = True
    try:
        if manager.active_components():
            raise PolicyError('Close local components first')
        if enabled:
            manager._run(ctl + ['disable', UUID])
        if staged:
            manager.apply(staged['target'], after_switch=lambda: install_service(manager.root, new, scratch))
        else:
            with manager.lock(), component_lock(manager.store, exclusive=True):
                manager.require_quiet()
                verify_inventory(manager.root)
                manager.require_quiet()
                exchange(manager.root, new)
    finally:
        if enabled:
            try:
                manager._run(ctl + ['enable', UUID])
            except PolicyError:
                restored = False
        if restart:
            with contextlib.suppress(OSError):
                subprocess.Popen(['/usr/bin/python3', '-I', '-B', str(manager.root/'app/transfer_service.py')],
                                 cwd=manager.root, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return restored


def upgrade(manager, tag, token, source, emit):
    root = manager.root
    release = latest_release()
    if (not release or release['tag_name'] != tag or identity(release) != token
            or version(tag) <= version(manager.current_version())):
        raise PolicyError('版本信息已变化，请重新检查更新。')
    git = (root/'.git').exists()
    if git:
        manager.clean()
    else:
        verify_inventory(root)
    with tempfile.TemporaryDirectory(prefix='.liquid-update-', dir=root.parent) as tmp:
        scratch = Path(tmp)
        path = scratch/'update.tar.gz'
        new = scratch/'new'
        download(release, path, lambda progress: emit('download', progress))
        emit('verify', None)
        revision = extract(path, new, tag)
        verify_inventory(new)
        if git:
            staged = manager.stage(tag)
            if revision != staged['target']:
                raise PolicyError('接收服务与源码版本不一致，请重新检查更新。')
            manager.prepare_ui('apply', revision)
        else:
            staged = None
            manager._run(['glib-compile-schemas', '--strict', str(new/'extension/schemas')])
        # Check for a replacement while the package was in transit, before GUI exit.
        current = latest_release()
        if not current or identity(current) != token:
            raise PolicyError('版本信息已变化，请重新检查更新。')
        emit('ready', None)
        wait_for_exit(source)
        restored = install(manager, staged, new, scratch)
    return ('已更新至 ' + tag + '。' + ('若桌面尚未刷新，请注销后重新登录。' if restored
            else '请重新启用桌面扩展。'))


def worker(tag, token, source, emit):
    manager = Maintenance()
    manager.store._directory()
    path = manager.store.root / '.software-update.lock'
    fd = manager.store._open_private(path, os.O_RDWR | os.O_CREAT | os.O_NONBLOCK)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            emit('error', '正在后台更新，请稍候。')
            return
        try:
            result = upgrade(manager, tag, token, source, emit)
            ok = True
        except Exception as exc:
            ok, result = False, message(exc)
        payload = dict(root=str(manager.root), ok=ok, message=result, tag=tag)
        with contextlib.suppress(OSError, PolicyError):
            atomic(manager.result_path, dump(payload), read(manager.result_path))
        emit('done' if ok else 'error', result)
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(['notify-send', '--app-name=Liquid Shell', '软件更新', result],
                           timeout=4, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finally:
        os.close(fd)
