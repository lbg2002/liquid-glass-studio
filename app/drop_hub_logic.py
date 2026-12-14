"""Pure backend store, geometry, and safe archiving logic for Drop Hub."""

from __future__ import annotations

import json
import math
import os
import stat
import time
import uuid
import unicodedata
import zipfile
from dataclasses import replace, asdict, dataclass, field
from pathlib import Path
import tempfile
from typing import Iterable, Optional, Sequence
from urllib.parse import unquote, urlparse

IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.svg'}
VALID_EDGES = {'right', 'left', 'top'}
PATH_KINDS = {'file', 'image', 'folder'}
URI_MIMES = (
    'text/uri-list',
    'x-special/gnome-copied-files',
    'application/vnd.code.uri-list',
    'codefiles',
    'ResourceURLs',
    'resourceurls',
    'text/x-moz-url',
)
URI_MAX_BYTES = 4 * 1024 * 1024
TEXT_MAX_BYTES = 1024 * 1024


def safe_display_text(raw: str) -> str:
    """Convert any string (possibly containing surrogate escapes) to valid UTF-8 for GTK labels."""
    return (raw or '').encode('utf-8', errors='replace').decode('utf-8')


def short_hub_title(raw: str, limit: int = 10) -> str:
    """Compact single-line title, counting common Unicode character clusters.

    Never change the stored name or path. Keep combining marks, variation
    selectors, emoji modifiers, regional-indicator pairs and ZWJ sequences
    together, and leave final pixel clipping to GTK/Pango.
    """
    title = ' '.join(safe_display_text(raw).splitlines())
    clusters = []
    for ch in title:
        cp = ord(ch)
        regional = 0x1F1E6 <= cp <= 0x1F1FF
        pair = (regional and clusters and len(clusters[-1]) == 1
                and 0x1F1E6 <= ord(clusters[-1]) <= 0x1F1FF)
        joined = (clusters and (unicodedata.category(ch).startswith('M')
                  or ch == '\u200d' or clusters[-1].endswith('\u200d')
                  or 0x1F3FB <= cp <= 0x1F3FF or pair))
        if joined:
            clusters[-1] += ch
        else:
            clusters.append(ch)
    limit = max(1, limit)
    if len(clusters) <= limit:
        return title
    return ''.join(clusters[:limit - 1]) + '…'


def detect_image_ext(data: bytes) -> str:
    """Detect real image extension from magic bytes; return '' if invalid."""
    if not data or len(data) < 6:
        return ''
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return '.png'
    if data.startswith(b'\xff\xd8\xff'):
        return '.jpg'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return '.gif'
    if data.startswith(b'BM') and len(data) >= 14:
        return '.bmp'
    return ''


def parse_uri_list(raw: str) -> list[str]:
    """Parse text/uri-list, x-special/gnome-copied-files, or newline file paths."""
    paths: list[str] = []
    lines = [ln.strip() for ln in (raw or '').splitlines()]
    if lines and lines[0] in ('copy', 'cut'):
        lines = lines[1:]
    for item in lines:
        if not item or item.startswith('#') or '\x00' in item:
            continue
        if len(item) >= 2 and item[0] == item[-1] and item[0] in ("'", '"'):
            item = item[1:-1].strip()
            if not item or '\x00' in item:
                continue
        if item.startswith('file://'):
            try:
                parsed = urlparse(item)
                if parsed.netloc not in ('', 'localhost'):
                    continue
                decoded = unquote(parsed.path, errors='surrogateescape')
            except ValueError:
                continue
            if decoded.startswith('/') and '\x00' not in decoded:
                paths.append(decoded)
        elif item.startswith('/') and os.path.exists(item):
            paths.append(item)
    return paths


def _decode_json_path_list(data: bytes) -> list[str]:
    if b'\x00' in data:
        return []
    try:
        loaded = json.loads(data.decode('utf-8', errors='replace'))
    except (ValueError, RecursionError):
        return []
    if isinstance(loaded, str):
        return parse_uri_list(loaded) if '\n' not in loaded else []
    if not isinstance(loaded, list):
        return []
    paths: list[str] = []
    for entry in loaded:
        if not isinstance(entry, str) or '\x00' in entry or '\n' in entry or '\r' in entry:
            continue
        item = entry.strip()
        if not item:
            continue
        paths.extend(parse_uri_list(item))
    return paths


def _decode_moz_url(data: bytes) -> list[str]:
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        raw = data.decode('utf-16', errors='replace')
    elif b'\x00' in data and (len(data) % 2 == 0):
        raw = data.decode('utf-16-le', errors='replace')
    else:
        if b'\x00' in data:
            return []
        raw = data.decode('utf-8', errors='replace')
    if '\x00' in raw:
        return []
    raw = raw.lstrip('\ufeff')
    # Mozilla text/x-moz-url is pairs of lines: url\ntitle
    url_lines = [ln.strip() for ln in raw.splitlines()[::2] if ln.strip()]
    return parse_uri_list('\n'.join(url_lines)) if url_lines else []


def decode_drop_bytes(mime_type: str, data: bytes) -> tuple[str, list[str] | bytes | str]:
    if not data:
        return 'empty', ''
    mime = mime_type.partition(';')[0].strip().lower()
    if mime.startswith('image/'):
        return ('image', data) if detect_image_ext(data) else ('empty', '')
    if mime in ('codefiles', 'resourceurls') and len(data) <= URI_MAX_BYTES:
        paths = _decode_json_path_list(data)
        if paths:
            return 'paths', paths
    elif mime == 'text/x-moz-url' and len(data) <= URI_MAX_BYTES:
        paths = _decode_moz_url(data)
        if paths:
            return 'paths', paths
    elif mime in ('text/uri-list', 'x-special/gnome-copied-files', 'application/vnd.code.uri-list') and len(data) <= URI_MAX_BYTES:
        if b'\x00' in data:
            return 'empty', ''
        paths = parse_uri_list(data.decode('utf-8', errors='replace'))
        if paths:
            return 'paths', paths
    elif mime in ('text/plain', 'utf8_string', 'string') and len(data) <= TEXT_MAX_BYTES:
        encoding = 'latin-1' if mime == 'string' else 'utf-8'
        raw_str = data.decode(encoding, errors='replace')
        if '\x00' in raw_str:
            cleaned = raw_str.replace('\x00', '').strip()
            return ('text', cleaned) if cleaned else ('empty', '')
        content = raw_str.strip()
        paths = parse_uri_list(content)
        if paths:
            return 'paths', paths
        if content:
            return 'text', content
    return 'empty', ''


@dataclass
class HubItem:
    id: str
    kind: str  # 'file' | 'image' | 'folder' | 'text'
    title: str
    path: str = ''
    text: str = ''
    size_bytes: int = 0
    is_dir: bool = False
    is_temp: bool = False
    selected: bool = False
    added_at: float = field(default_factory=time.time)
    source_dir: str = ''
    pinned: bool = False

    def __post_init__(self) -> None:
        if self.is_dir and self.kind == 'file':
            self.kind = 'folder'
        if self.kind == 'folder':
            self.is_dir = True


def _existing_real_path(path: str) -> str:
    if not isinstance(path, str) or not path or '\x00' in path:
        return ''
    try:
        real_path = os.path.realpath(path)
        return real_path if os.path.exists(real_path) else ''
    except (OSError, ValueError):
        return ''


def build_drag_payloads(items: Sequence[HubItem]) -> dict:
    item_ids: list[str] = []
    file_paths: list[str] = []
    file_kinds: list[str] = []
    texts: list[str] = []
    for item in items:
        if item.kind == 'text' and item.text:
            texts.append(item.text)
        elif item.kind in PATH_KINDS and (path := _existing_real_path(item.path)):
            file_paths.append(path)
            file_kinds.append(item.kind)
        else:
            continue
        item_ids.append(item.id)

    uris = [Path(path).as_uri() for path in file_paths]
    return {
        'item_ids': item_ids,
        'file_paths': file_paths,
        'uris': uris,
        'uri_list_bytes': ('\r\n'.join(uris) + '\r\n').encode('utf-8') if uris else b'',
        'gnome_copied_bytes': ('copy\n' + '\n'.join(uris)).encode('utf-8') if uris else b'',
        'text': '\n'.join(texts),
        'thumb_path': file_paths[0] if file_kinds == ['image'] else '',
    }


def format_size(size_bytes: int, is_dir: bool = False, kind: str = 'file') -> str:
    if kind == 'text':
        return '文本片段'
    if is_dir or kind == 'folder':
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
        return 108, 520, (0, 206, 26, 108)
    if norm == 'top':
        return 560, 108, (198, 0, 164, 24)
    return 108, 520, (82, 206, 26, 108)


class HubStore:
    """SuperHub staging store with session recovery and isolated temp-file cleanup."""

    def __init__(self, temp_dir: str | Path, max_items: int = 30):
        self.temp_dir = Path(temp_dir).resolve()
        self.max_items = max(1, int(max_items))
        self._state_path = self.temp_dir / 'state.json'
        self._retired_temp_paths: list[str] = []
        self.items = self.load_state()

    def load_state(self) -> list[HubItem]:
        try:
            records = json.loads(self._state_path.read_text(encoding='utf-8'))
        except (OSError, ValueError, RecursionError):
            return []
        if not isinstance(records, list):
            return []

        items = []
        ids = set()
        for record in records:
            if not isinstance(record, dict):
                continue
            item_id = record.get('id')
            kind = record.get('kind')
            title = record.get('title')
            if not isinstance(item_id, str) or not item_id or item_id in ids:
                continue
            if not isinstance(kind, str) or kind not in PATH_KINDS | {'text'}:
                continue
            if not isinstance(title, str):
                continue
            path = record.get('path', '')
            source_dir = record.get('source_dir', '')
            note = record.get('text', '')
            if not all(isinstance(value, str) for value in (path, source_dir, note)):
                continue
            is_temp = False
            is_dir = False
            if kind == 'text':
                if not note.strip():
                    continue
                path = source_dir = ''
            else:
                stored_path = path
                if not os.path.isabs(stored_path) or not (path := _existing_real_path(stored_path)):
                    continue
                is_dir = os.path.isdir(path)
                if is_dir:
                    kind = 'folder'
                is_temp = (
                    kind == 'image'
                    and record.get('is_temp') is True
                    and stored_path == path
                    and Path(path).parent == self.temp_dir
                    and Path(path) != self._state_path
                )
                if 'source_dir' not in record and not is_temp:
                    source_dir = os.path.basename(os.path.dirname(path))
            size = record.get('size_bytes')
            added_at = record.get('added_at')
            title_safe = safe_display_text(title)
            source_dir_safe = safe_display_text(source_dir)
            if not title_safe:
                continue
            items.append(HubItem(
                id=item_id,
                kind=kind,
                title=title_safe,
                path=path,
                text=safe_display_text(note) if kind == 'text' else '',
                size_bytes=max(0, size) if type(size) is int else 0,
                is_dir=is_dir,
                is_temp=is_temp,
                pinned=record.get("pinned") is True,
                selected=record.get('selected') is True,
                added_at=added_at if type(added_at) is int or (
                    type(added_at) is float and math.isfinite(added_at)
                ) else time.time(),
                source_dir=source_dir_safe,
            ))
            ids.add(item_id)
            if len(items) == self.max_items:
                break
        return items

    def save_state(self) -> None:
        stream = tempfile.NamedTemporaryFile(
            mode='w', encoding='utf-8', dir=self._ensure_temp_dir(),
            prefix='.state-', suffix='.tmp', delete=False,
        )
        pending = Path(stream.name)
        try:
            with stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump([asdict(item) for item in self.items], stream)
            os.replace(pending, self._state_path)
        finally:
            pending.unlink(missing_ok=True)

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
            path = Path(path_str)
            if path.parent == self.temp_dir and path != self._state_path:
                path.unlink(missing_ok=True)
        except (OSError, ValueError):
            pass

    def _unlink_if_temp(self, item: HubItem) -> None:
        if item.is_temp:
            self._unlink_path_if_temp(item.path)

    def _commit_items(self, candidate, keep_temp=False):
        previous = self.items
        self.items = sorted(candidate, key=lambda it: not it.pinned)[:self.max_items]
        try:
            self.save_state()
        except Exception:
            self.items = previous
            raise
        retained = {item.id for item in self.items}
        for item in previous:
            if item.is_temp and item.id not in retained:
                if keep_temp:
                    self._retired_temp_paths.append(item.path)
                else:
                    self._unlink_if_temp(item)

    def toggle_pin(self, uid):
        item = next((i for i in self.items if i.id == uid), None)
        if not item:
            return False
        if not item.pinned and sum(i.pinned for i in self.items) >= self.max_items - 1:
            return False  # reserve one slot for incoming items
        self._commit_items([replace(i, pinned=not i.pinned) if i is item else i for i in self.items])
        return True

    def expire_copies(self, hours, now=None):
        if hours not in (1, 24, 168):
            return 0
        cutoff = (time.time() if now is None else now) - hours * 3600
        return self.remove_ids([i.id for i in self.items if not i.pinned and
                                (i.is_temp or i.kind == 'text') and i.added_at <= cutoff])

    def clear_unpinned(self):
        self._commit_items([i for i in self.items if i.pinned])

    def add_paths(self, paths: Iterable[str]) -> int:
        candidate = list(self.items)
        self.last_overflow = 0
        added = 0
        for raw in paths:
            if not raw:
                continue
            real_p = _existing_real_path(str(raw))
            if not real_p:
                continue
            if any(it.path == real_p for it in candidate):
                continue
            is_dir = os.path.isdir(real_p)
            size_bytes = 0
            if not is_dir:
                try:
                    size_bytes = os.path.getsize(real_p)
                except OSError:
                    size_bytes = 0
            ext = os.path.splitext(real_p)[1].lower()
            kind = 'folder' if is_dir else ('image' if ext in IMAGE_EXTS else 'file')
            item = HubItem(
                id=uuid.uuid4().hex[:12],
                kind=kind,
                title=safe_display_text(os.path.basename(real_p) or real_p),
                path=real_p,
                size_bytes=size_bytes,
                is_dir=is_dir,
                is_temp=False,
                source_dir=safe_display_text(os.path.basename(os.path.dirname(real_p))),
            )
            candidate.insert(0, item)
            added += 1
        if added:
            self.last_overflow = max(0, len(candidate) - self.max_items)
            self._commit_items(candidate)
        return min(added, self.max_items - sum(i.pinned for i in self.items))

    def add_temp_image_bytes(self, img_bytes: bytes, prefix: str = 'drop-img') -> Optional[HubItem]:
        ext = detect_image_ext(img_bytes)
        if not ext:
            return None
        safe_prefix = ''.join(ch for ch in prefix if ch.isalnum() or ch in ('-', '_')) or 'drop-img'
        tdir = self._ensure_temp_dir()
        filename = f'{safe_prefix}-{int(time.time())}-{uuid.uuid4().hex[:6]}{ext}'
        out = tdir / filename
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            remaining = memoryview(img_bytes)
            while remaining:
                count = os.write(fd, remaining)
                if count <= 0:
                    raise OSError('Image write stalled')
                remaining = remaining[count:]
        except Exception:
            out.unlink(missing_ok=True)
            raise
        finally:
            os.close(fd)
        item = HubItem(
            id=uuid.uuid4().hex[:12],
            kind='image',
            title=filename,
            path=str(out),
            size_bytes=len(img_bytes),
            is_dir=False,
            is_temp=True,
        )
        try:
            self._commit_items([item, *self.items])
        except Exception:
            self._unlink_if_temp(item)
            raise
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
        try:
            self._commit_items([item, *self.items])
        except Exception:
            self._unlink_if_temp(item)
            raise
        return item

    def set_selected(self, item_id: str, selected: bool) -> bool:
        for it in self.items:
            if it.id == item_id:
                if it.selected != bool(selected):
                    it.selected = bool(selected)
                    self.save_state()
                return True
        return False

    def toggle_selected(self, item_id: str) -> bool:
        for it in self.items:
            if it.id == item_id:
                it.selected = not it.selected
                self.save_state()
                return it.selected
        return False

    def select_all(self, selected: bool) -> None:
        selected = bool(selected)
        if all(it.selected == selected for it in self.items):
            return
        for it in self.items:
            it.selected = selected
        self.save_state()

    def selected_count(self) -> int:
        return sum(1 for it in self.items if it.selected)

    def get_drag_items(self, anchor_id: Optional[str] = None, visible=None) -> list[HubItem]:
        items = [i for i in self.items if visible is None or i.id in visible]
        selected = [it for it in items if it.selected]
        if anchor_id is None:
            return selected or items
        anchor = next((it for it in items if it.id == anchor_id), None)
        if anchor is None:
            return []
        if anchor.selected and len(selected) > 1:
            return selected
        return [anchor]

    def remove_ids(self, ids: Iterable[str], keep_temp_until_cleanup: bool = False) -> int:
        id_set = set(ids)
        if not id_set:
            return 0
        kept = [item for item in self.items if item.id not in id_set]
        removed = len(self.items) - len(kept)
        if removed:
            self._commit_items(kept, keep_temp_until_cleanup)
        return removed

    def clear(self) -> int:
        count = len(self.items)
        if count or self._state_path.exists():
            self._commit_items([])
        for rp in self._retired_temp_paths:
            self._unlink_path_if_temp(rp)
        self._retired_temp_paths = []
        return count

    def cleanup(self) -> None:
        if any(i.pinned for i in self.items):
            self._commit_items([replace(i, selected=False) for i in self.items if i.pinned])
            for path in self._retired_temp_paths:
                self._unlink_path_if_temp(path)
            self._retired_temp_paths.clear()
            return
        self.clear()
        try:
            self._state_path.unlink(missing_ok=True)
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
    with zf.open(info, 'w') as dst, os.fdopen(fd, 'rb', closefd=False) as fh:
        while True:
            buf = fh.read(64 * 1024)
            if not buf:
                break
            dst.write(buf)
    return True


def _walk_dir_fd(zf: zipfile.ZipFile, dir_fd: int, rel_prefix: str, unique_arc, skip_dev_ino: tuple[int, int], skipped) -> int:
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
                written += _walk_dir_fd(zf, child_fd, arc, unique_arc, skip_dev_ino, skipped)
            elif stat.S_ISREG(st.st_mode):
                if _write_fd_to_zip(zf, unique_arc(arc), child_fd):
                    written += 1
        except OSError:
            skipped.append(arc)
            continue
        finally:
            if child_fd is not None:
                try:
                    os.close(child_fd)
                except OSError:
                    pass
    return written


def safe_zip_items(items: Sequence[HubItem], out_dir: str | Path, skipped=None) -> Optional[str]:
    """Archive verified regular non-symlink files (plus text snippets) safely into out_dir."""
    if not items:
        return None
    skipped = [] if skipped is None else skipped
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
                if not item.path or '\x00' in item.path:
                    continue
                raw_path = os.path.normpath(item.path)
                fd = None
                try:
                    fd = os.open(raw_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                    st = os.fstat(fd)
                    if (st.st_dev, st.st_ino) == skip_dev_ino:
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        root_name = os.path.basename(os.path.normpath(raw_path)) or 'folder'
                        written += _walk_dir_fd(zf, fd, root_name, unique_arc, skip_dev_ino, skipped)
                    elif stat.S_ISREG(st.st_mode):
                        if _write_fd_to_zip(zf, unique_arc(os.path.basename(raw_path)), fd):
                            written += 1
                except OSError:
                    skipped.append(item.title)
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

def duplicates(items):
    """Compare only regular files of equal size, never mutate the source."""
    import hashlib
    groups = {}
    matches = set()
    for item in items:
        if not item.path or item.is_dir:
            continue
        try:
            info = os.stat(item.path, follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                groups.setdefault(info.st_size, []).append(item)
        except OSError:
            continue
    for group in groups.values():
        if len(group) < 2:
            continue
        seen = {}
        for item in group:
            try:
                with open(item.path, 'rb', opener=lambda p,f: os.open(p, f|os.O_NOFOLLOW|os.O_NONBLOCK)) as stream:
                    before = os.fstat(stream.fileno())
                    if not stat.S_ISREG(before.st_mode):
                        continue
                    digest = hashlib.file_digest(stream, 'sha256').digest()
                    if os.fstat(stream.fileno()).st_mtime_ns != before.st_mtime_ns:
                        continue
                if digest in seen:
                    matches.update((seen[digest], item.id))
                else:
                    seen[digest] = item.id
            except OSError:
                continue
    return matches


def drag_zone(edge, width, height):
    """Logical pixels, bounded to the stationary window around the tab."""
    if edge == 'top':
        span = min(width, 420)
        return ((width-span)//2, 0, span, min(height, 56))
    span = min(height, 300)
    depth = min(width, 56)
    return (0 if edge == 'left' else width-depth, (height-span)//2, depth, span)


def stack_items(items, limit=3):
    return sorted(items, key=lambda item: item.added_at, reverse=True)[:limit]
