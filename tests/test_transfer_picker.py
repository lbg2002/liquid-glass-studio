import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from transfer_picker import Adw, Gio, build_window

Adw.init()
app = Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)
assert app.register(None)
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp).resolve()
    files = [base / f"报告 {i}.pdf" for i in range(10)]
    for file in files:
        file.touch()
    (base / 'unrelated').touch()
    window, rows = build_window(app, files)
    assert rows.get_row_at_index(len(files)) is None
    assert rows.get_row_at_index(0).path == files[0]
    files[0].unlink()
    files[0].symlink_to(files[1])
    with patch.object(Gio.AppInfo, 'launch_default_for_uri', return_value=True) as launch:
        rows.emit('row-activated', rows.get_row_at_index(0))
        launch.assert_not_called()
        rows.emit('row-activated', rows.get_row_at_index(1))
        launch.assert_called_once_with(files[1].as_uri(), None)
print('RECEIPT_PICKER_OK')

# Exercise the actual Cairo/Pango surface, network churn and stale probe guard.
import cairo
import threading
from drop_hub_flow import DropHubFlowWindow, LocalSendDevice

with patch.object(DropHubFlowWindow, '_start_scan'):
    window = DropHubFlowWindow(None, [__file__])
    token = window._scan_stop = threading.Event()
    phone = LocalSendDevice('a'*64, '测试手机 · 家庭', '192.168.1.23', device_type='mobile')
    window._add_device(phone, token)
    window._add_device(LocalSendDevice('b'*64, '电脑', '192.168.1.24'), token)
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 428, 332))
    window._on_draw(None, cr, 428, 332)
    assert len(window._orb_rects) == 2 and window._layouts
    assert not cr.has_current_point()
    for i in range(5):
        window._add_device(LocalSendDevice(str(i)*64, '平板', f'192.168.1.{30+i}'), token)
    assert window._stack.get_visible_child_name() == 'list'
    window._search.set_text('手机')
    assert [r.device for r in window._rows.values() if window._matches(r)] == [phone]
    window._add_device(LocalSendDevice('A'*64, '新设备名', '192.168.1.56'), token)
    assert len(window._rows) == 7 and window._devices[0].ip == '192.168.1.56'
    window._last_device = phone
    window._pin_entry.set_text('1234')
    window._network_changed()
    timer = window._reset_id
    window._network_changed()
    assert timer and timer == window._reset_id and token.is_set()
    window._on_probe_done(phone, phone.ip, phone.port, token)
    assert not window._devices and not window._orb_rects and not window._rows
    assert not window._last_device and not window._pin_entry.get_text()
    window._on_close_request()
    assert not window._reset_id
    window.destroy()
print('TRANSFER_FLOW_OK')


from gi.repository import GLib
from unittest.mock import Mock
import time
import transfer_service as service
from localsend_client import TransferProgress

with patch.object(DropHubFlowWindow, '_start_scan'), patch.object(service, 'watch_status'):
    window = DropHubFlowWindow(None, [])
    assert not window._stack.get_visible()
    window._receive_status('可接收 · 53317', False)
    assert window._receive.get_label() == '重新广播'
    window._on_close_request()
    window.destroy()

    window = DropHubFlowWindow(None, [__file__])
    window._client = client = Mock()
    def direct(device, paths, report, cancel, pin):
        assert device == phone and paths == [__file__] and pin == '1234'
        report(TransferProgress('done', 100, 4, 4))
    client.send_files.side_effect = direct
    with patch.object(service, 'settings', return_value={'mode':'eco'}), \
         patch.object(service, 'ensure', side_effect=service.ComponentUnavailable('missing')), \
         patch.object(service, 'call') as call:
        window._dispatch(phone, '1234')
        deadline = time.monotonic() + 4
        while window._transferring and time.monotonic() < deadline:
            GLib.MainContext.default().iteration(False)
            time.sleep(.01)
        assert window._progress.phase == 'done'
        client.send_files.assert_called_once()
        call.assert_not_called()
    window._on_close_request()
    window.destroy()
print('TRANSFER_DIRECT_FALLBACK_OK')
