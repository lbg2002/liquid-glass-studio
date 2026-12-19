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
