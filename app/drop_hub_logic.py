"""Pure backend store, geometry, and safe archiving logic for Drop Hub."""

from __future__ import annotations

import os
import stat
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
import tempfile
from typing import Iterable, Optional, Sequence
from urllib.parse import unquote, urlparse

IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.svg'}
VALID_EDGES = {'right', 'left', 'top'}


def parse_uri_list(raw: str) -> list[str]:
    """Parse text/uri-list, x-special/gnome-copied-files, or newline file paths."""
    paths: list[str] = []
    lines = [ln.strip() for ln in (raw or '').splitlines()]
    if lines and lines[0] in ('copy', 'cut'):
        lines = lines[1:]
    for item in lines:
        if not item or item.startswith('#') or '\x00' in item:
            continue
        if item.startswith('file://'):
            try:
                parsed = urlparse(item)
                if parsed.netloc not in ('', 'localhost'):
                    continue
                decoded = unquote(parsed.path or '')
            except ValueError:
                continue
            if decoded and '\x00' not in decoded:
                paths.append(decoded)
        elif item.startswith('/') and os.path.exists(item):
            paths.append(item)
    return paths


@dataclass
class HubItem:
    id: str
    kind: str  # 'file' | 'image' | 'text'
    title: str
    path: str = ''
    text: str = ''
    size_bytes: int = 0
    is_dir: bool = False
    is_temp: bool = False
    selected: bool = False
    added_at: float = field(default_factory=time.time)


def format_size(size_bytes: int, is_dir: bool = False, kind: str = 'file') -> str:
    if kind == 'text':
        return '文本片段'
    if is_dir:
        return '文件夹'
    if size_bytes < 1024:
        return f'{max(0, size_bytes)} B'
    if size_bytes < 1024 * 1024:
        return f'{size_bytes / 1024:.1f} KB'
    if size_bytes < 1024 * 1024 * 1024:
        return f'{size_bytes / (1024 * 1024):.1f} MB'
    return f'{size_bytes / (1024 * 1024 * 1024):.2f} GB'


def compute_window_geometry(edge: str) -> tuple[int, int, tuple[int, int, int, int]]:
    """Return (win_w, win_h, (hx, hy, hw, hh)) for the collapsed handle inside transparent window."""
    norm = edge if edge in VALID_EDGES else 'right'
    if norm == 'left':
        return 316, 440, (0, 162, 18, 116)
    if norm == 'top':
        return 440, 292, (158, 0, 124, 18)
    return 316, 440, (298, 162, 18, 116)


class HubStore:
    """In-memory SuperHub staging store with isolated temp-file cleanup."""

    def __init__(self, temp_dir: str | Path, max_items: int = 30):
        self.temp_dir = Path(temp_dir).resolve()
        self.max_items = max(1, int(max_items))
        self.items: list[HubItem] = []
        self._retired_temp_paths: list[str] = []

    def _ensure_temp_dir(self) -> Path:
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.temp_dir, 0o700)
        except OSError:
            pass
        return self.temp_dir

    def _unlink_path_if_temp(self, path_str: str) -> None:
        if not path_str:
            return
        try:
            real_p = Path(path_str).resolve()
            if real_p != self.temp_dir and self.temp_dir in real_p.parents:
                if real_p.is_file() or real_p.is_symlink():
                    real_p.unlink(missing_ok=True)
        except OSError:
            pass

    def _unlink_if_temp(self, item: HubItem) -> None:
        if item.is_temp:
            self._unlink_path_if_temp(item.path)

    def _trim_excess(self) -> None:
        while len(self.items) > self.max_items:
            evicted = self.items.pop()
            self._unlink_if_temp(evicted)

    def add_paths(self, paths: Iterable[str]) -> int:
        added = 0
        for raw in paths:
            if not raw:
                continue
            raw_s = str(raw)
            try:
                real_p = os.path.realpath(raw_s)
            except OSError:
                continue
            if not os.path.exists(real_p):
                continue
            if any(it.path == real_p for it in self.items):
                continue
            is_dir = os.path.isdir(real_p)
            size_bytes = 0
            if not is_dir:
                try:
                    size_bytes = os.path.getsize(real_p)
                except OSError:
                    size_bytes = 0
            ext = os.path.splitext(real_p)[1].lower()
            kind = 'image' if (not is_dir and ext in IMAGE_EXTS) else 'file'
            item = HubItem(
                id=uuid.uuid4().hex[:12],
                kind=kind,
                title=os.path.basename(real_p) or real_p,
                path=real_p,
                size_bytes=size_bytes,
                is_dir=is_dir,
                is_temp=False,
            )
            self.items.insert(0, item)
            added += 1
        self._trim_excess()
        return added

    def add_temp_image_bytes(self, png_bytes: bytes, prefix: str = 'drop-img') -> Optional[HubItem]:
        if not png_bytes:
            return None
        safe_prefix = ''.join(ch for ch in prefix if ch.isalnum() or ch in ('-', '_')) or 'drop-img'
        tdir = self._ensure_temp_dir()
        filename = f'{safe_prefix}-{int(time.time())}-{uuid.uuid4().hex[:6]}.png'
        out = tdir / filename
        out.write_bytes(png_bytes)
        item = HubItem(
            id=uuid.uuid4().hex[:12],
            kind='image',
            title=filename,
            path=str(out),
            size_bytes=len(png_bytes),
            is_dir=False,
            is_temp=True,
        )
        self.items.insert(0, item)
        self._trim_excess()
        return item

    def add_text(self, raw_text: str) -> Optional[HubItem]:
        text = (raw_text or '').strip()
        if not text:
            return None
        if any(it.kind == 'text' and it.text == text for it in self.items):
            return None
        first_line = text.splitlines()[0].strip()
        title = (first_line[:44] + '…') if len(first_line) > 44 else first_line
        item = HubItem(
            id=uuid.uuid4().hex[:12],
            kind='text',
            title=title or '文本片段',
            text=text,
            size_bytes=len(text.encode('utf-8')),
        )
        self.items.insert(0, item)
        self._trim_excess()
        return item

    def set_selected(self, item_id: str, selected: bool) -> bool:
        for it in self.items:
            if it.id == item_id:
                it.selected = bool(selected)
                return True
        return False

    def toggle_selected(self, item_id: str) -> bool:
        for it in self.items:
            if it.id == item_id:
                it.selected = not it.selected
                return it.selected
        return False

    def select_all(self, selected: bool) -> None:
        for it in self.items:
            it.selected = bool(selected)

    def selected_count(self) -> int:
        return sum(1 for it in self.items if it.selected)

    def get_drag_items(self, anchor_id: Optional[str] = None) -> list[HubItem]:
        selected = [it for it in self.items if it.selected]
        if anchor_id is None:
            return selected if selected else list(self.items)
        anchor = next((it for it in self.items if it.id == anchor_id), None)
        if anchor is None:
            return []
        if anchor.selected and len(selected) > 1:
            return selected
        return [anchor]

    def remove_ids(self, ids: Iterable[str], keep_temp_until_cleanup: bool = False) -> int:
        id_set = set(ids)
        if not id_set:
            return 0
        kept: list[HubItem] = []
        removed = 0
        for it in self.items:
            if it.id in id_set:
                if it.is_temp and keep_temp_until_cleanup:
                    self._retired_temp_paths.append(it.path)
                else:
                    self._unlink_if_temp(it)
                removed += 1
            else:
                kept.append(it)
        self.items = kept
        return removed

    def clear(self) -> int:
        count = len(self.items)
        for it in self.items:
            self._unlink_if_temp(it)
        for rp in self._retired_temp_paths:
            self._unlink_path_if_temp(rp)
        self._retired_temp_paths = []
        self.items = []
        return count

    def cleanup(self) -> None:
        self.clear()
        try:
            if self.temp_dir.exists() and not any(self.temp_dir.iterdir()):
                self.temp_dir.rmdir()
        except OSError:
            pass


def _write_fd_to_zip(zf: zipfile.ZipFile, arcname: str, fd: int) -> bool:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        return False
    info = zipfile.ZipInfo(arcname)
    info.date_time = time.localtime(st.st_mtime)[:6]
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (stat.S_IMODE(st.st_mode) & 0o777) << 16
    chunks = []
    with os.fdopen(fd, 'rb', closefd=False) as fh:
        while True:
            buf = fh.read(64 * 1024)
            if not buf:
                break
            chunks.append(buf)
    zf.writestr(info, b''.join(chunks))
    return True


def _walk_dir_fd(zf: zipfile.ZipFile, dir_fd: int, rel_prefix: str, unique_arc, skip_dev_ino: tuple[int, int]) -> int:
    written = 0
    with os.scandir(dir_fd) as it:
        entries = list(it)
    for entry in entries:
        name = entry.name
        arc = f'{rel_prefix}/{name}' if rel_prefix else name
        child_fd = None
        try:
            child_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
            st = os.fstat(child_fd)
            if (st.st_dev, st.st_ino) == skip_dev_ino:
                continue
            if stat.S_ISDIR(st.st_mode):
                written += _walk_dir_fd(zf, child_fd, arc, unique_arc, skip_dev_ino)
            elif stat.S_ISREG(st.st_mode):
                if _write_fd_to_zip(zf, unique_arc(arc), child_fd):
                    written += 1
        except OSError:
            continue
        finally:
            if child_fd is not None:
                try:
                    os.close(child_fd)
                except OSError:
                    pass
    return written


def safe_zip_items(items: Sequence[HubItem], out_dir: str | Path) -> Optional[str]:
    """Archive verified regular non-symlink files (plus text snippets) safely into out_dir."""
    if not items:
        return None
    target_dir = Path(out_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = str(target_dir / f'liquid-hub-{int(time.time())}-{uuid.uuid4().hex[:4]}.zip')
    real_out = os.path.realpath(out_path)
    fd_tmp, tmp_path = tempfile.mkstemp(dir=str(target_dir), prefix='.liquid-hub-', suffix='.zip.tmp')
    os.close(fd_tmp)
    tmp_stat = os.lstat(tmp_path)
    skip_dev_ino = (tmp_stat.st_dev, tmp_stat.st_ino)
    written = 0
    seen_arcnames: set[str] = set()

    def unique_arc(name: str) -> str:
        clean = name.replace('\0', '_')
        if clean not in seen_arcnames:
            seen_arcnames.add(clean)
            return clean
        stem, ext = os.path.splitext(clean)
        idx = 2
        while f'{stem}-{idx}{ext}' in seen_arcnames:
            idx += 1
        cand = f'{stem}-{idx}{ext}'
        seen_arcnames.add(cand)
        return cand

    try:
        with zipfile.ZipFile(tmp_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            txt_idx = 1
            for item in items:
                if item.kind == 'text' and item.text:
                    arc = unique_arc(f'note-{txt_idx}.txt')
                    zf.writestr(arc, item.text.encode('utf-8'))
                    txt_idx += 1
                    written += 1
                    continue
                raw_path = item.path
                if not raw_path or os.path.islink(raw_path):
                    continue
                fd = None
                try:
                    fd = os.open(raw_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    st = os.fstat(fd)
                    if (st.st_dev, st.st_ino) == skip_dev_ino:
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        root_name = os.path.basename(os.path.normpath(raw_path)) or 'folder'
                        written += _walk_dir_fd(zf, fd, root_name, unique_arc, skip_dev_ino)
                    elif stat.S_ISREG(st.st_mode):
                        if _write_fd_to_zip(zf, unique_arc(os.path.basename(raw_path)), fd):
                            written += 1
                except OSError:
                    continue
                finally:
                    if fd is not None:
                        try:
                            os.close(fd)
                        except OSError:
                            pass

        if written == 0:
            os.unlink(tmp_path)
            return None
        os.replace(tmp_path, real_out)
        return real_out
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        return None
