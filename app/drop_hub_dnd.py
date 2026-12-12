"""GTK 4 drag and drop for the Drop Hub, with MIME-first asynchronous reads."""

from __future__ import annotations

import os
import sys
from collections import deque
from typing import Callable, Optional

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk

if __package__:
    from .drop_hub_logic import (
        TEXT_MAX_BYTES, URI_MAX_BYTES, URI_MIMES, HubItem, build_drag_payloads, decode_drop_bytes,
        parse_uri_list,
    )
else:
    from drop_hub_logic import (
        TEXT_MAX_BYTES, URI_MAX_BYTES, URI_MIMES, HubItem, build_drag_payloads, decode_drop_bytes,
        parse_uri_list,
    )

PORTAL_MIMES = ('application/vnd.portal.filetransfer', 'application/vnd.portal.files')
IMAGE_MIMES = ('image/png', 'image/jpeg', 'image/webp', 'image/bmp')
TEXT_MIMES = ('text/plain;charset=utf-8', 'text/plain', 'UTF8_STRING', 'STRING')
DROP_MIMES = URI_MIMES + PORTAL_MIMES + IMAGE_MIMES + TEXT_MIMES
FILE_LIST_TYPE = Gdk.FileList.__gtype__
FILE_TYPE = Gio.File.__gtype__
TEXTURE_TYPE = Gdk.Texture.__gtype__
STRING_TYPE = GObject.TYPE_STRING
DROP_TYPES = (FILE_LIST_TYPE, FILE_TYPE, TEXTURE_TYPE, STRING_TYPE)
DROP_ACTIONS = Gdk.DragAction.COPY | Gdk.DragAction.LINK
NO_ACTION = Gdk.DragAction(0)
IMAGE_MAX_BYTES = 32 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024
PRIORITY = GLib.PRIORITY_DEFAULT


def _debug(error: Exception) -> None:
    if os.environ.get('LIQUID_DROP_HUB_DEBUG') == '1':
        print(f'Drop Hub DnD: {error}', file=sys.stderr)


def _drop_action(drop: Gdk.Drop) -> Gdk.DragAction:
    actions = drop.get_actions()
    if actions & Gdk.DragAction.COPY:
        return Gdk.DragAction.COPY
    return actions & Gdk.DragAction.LINK


def _drop_attempts(formats: Gdk.ContentFormats):
    # Check actual MIME offers before asking GDK to deserialize anything; tag category to avoid limit bypass.
    # Avoid union_deserialize_gtypes(): it consumes a boxed ContentFormats
    # reference and can crash under PyGObject/GTK 4.14. Match the MIME and
    # native GType offers directly; keep portal and registered image fallback.
    has_raw_uri = False
    for mime in URI_MIMES:
        if formats.contain_mime_type(mime):
            if mime != 'text/x-moz-url':
                has_raw_uri = True
            yield mime, URI_MAX_BYTES, 'uri'
    if not has_raw_uri:
        portal_offered = any(formats.contain_mime_type(mime) for mime in PORTAL_MIMES)
        if portal_offered or formats.contain_gtype(FILE_LIST_TYPE):
            yield FILE_LIST_TYPE, 0, 'uri_typed'
            yield FILE_TYPE, 0, 'uri_typed'
        elif formats.contain_gtype(FILE_TYPE):
            yield FILE_TYPE, 0, 'uri_typed'
    has_raw_img = False
    for mime in IMAGE_MIMES:
        if formats.contain_mime_type(mime):
            has_raw_img = True
            yield mime, IMAGE_MAX_BYTES, 'image'
    if not has_raw_img:
        native_texture = formats.contain_gtype(TEXTURE_TYPE)
        if not native_texture:
            offered = set(formats.get_mime_types())
            native_texture = any(offered.intersection(fmt.get_mime_types())
                                 for fmt in GdkPixbuf.Pixbuf.get_formats())
        if native_texture:
            yield TEXTURE_TYPE, 0, 'image_typed'
    has_raw_txt = False
    for mime in TEXT_MIMES:
        if formats.contain_mime_type(mime):
            has_raw_txt = True
            yield mime, TEXT_MAX_BYTES, 'text'
    if not has_raw_txt and formats.contain_gtype(STRING_TYPE):
        yield STRING_TYPE, 0, 'text_typed'


class _DropRead:
    """Track one accepted drop through its ordered reads, deadline, and single finish."""

    def __init__(self, drop: Gdk.Drop, action: Gdk.DragAction, controller: DropHubDndController):
        self._drop = drop
        self._action = action
        self._controller = controller
        self._attempts = deque(_drop_attempts(drop.get_formats()))
        self._cancellable = Gio.Cancellable()
        self._timeout_id = 0
        self._finished = False

    def start(self) -> None:
        self._controller._active_reads.add(self)
        self._timeout_id = GLib.timeout_add_seconds(8, self._on_timeout)
        self._try_next()

    def _on_timeout(self) -> bool:
        self._timeout_id = 0
        self.cancel(notify_hover=True)
        return GLib.SOURCE_REMOVE

    def cancel(self, notify_hover: bool = False) -> None:
        self._cancellable.cancel()
        self._finish(NO_ACTION, notify_hover=notify_hover)

    def _try_next(self) -> None:
        if self._finished or self._cancellable.is_cancelled():
            return
        while self._attempts:
            offered, limit, _cat = self._attempts.popleft()
            try:
                if limit:
                    self._drop.read_async([offered], PRIORITY, self._cancellable, self._read_ready, limit)
                else:
                    self._drop.read_value_async(offered, PRIORITY, self._cancellable, self._value_ready)
                return
            except Exception as error:
                _debug(error)
        GLib.idle_add(self._finish, NO_ACTION)

    def _finish(self, action: Gdk.DragAction, notify_hover: bool = True) -> bool:
        if not self._finished:
            self._finished = True
            if self._timeout_id:
                GLib.source_remove(self._timeout_id)
                self._timeout_id = 0
            self._controller._active_reads.discard(self)
            try:
                self._drop.finish(action)
            except Exception as error:
                _debug(error)
            if notify_hover and not self._controller._active_reads:
                self._controller._on_drag_hover(False)
        return GLib.SOURCE_REMOVE

    def _read_ready(self, drop: Gdk.Drop, result: Gio.AsyncResult, limit: int) -> None:
        if self._finished or self._cancellable.is_cancelled():
            return
        try:
            stream, mime = drop.read_finish(result)
            if stream is not None:
                self._read_chunk(stream, mime, limit, bytearray())
                return
        except Exception as error:
            _debug(error)
        self._try_next()

    def _read_chunk(self, stream: Gio.InputStream, mime: str, limit: int, data: bytearray) -> None:
        def chunk_ready(stream: Gio.InputStream, result: Gio.AsyncResult) -> None:
            if self._finished or self._cancellable.is_cancelled():
                self._close_stream(stream)
                return
            decoded = ('empty', '')
            try:
                chunk = stream.read_bytes_finish(result).get_data()
                if chunk:
                    if len(data) + len(chunk) <= limit:
                        data.extend(chunk)
                        self._read_chunk(stream, mime, limit, data)
                        return
                    _debug(ValueError(f'{mime} drop exceeds {limit} bytes'))
                else:
                    decoded = decode_drop_bytes(mime, bytes(data))
            except Exception as error:
                _debug(error)
            self._close_stream(stream)
            self._deliver(*decoded)

        try:
            # Request one extra byte at the limit to distinguish EOF from truncation.
            stream.read_bytes_async(min(READ_CHUNK_BYTES, limit - len(data) + 1),
                                    PRIORITY, self._cancellable, chunk_ready)
        except Exception as error:
            _debug(error)
            self._close_stream(stream)
            self._try_next()

    @staticmethod
    def _close_stream(stream: Gio.InputStream) -> None:
        def closed(stream: Gio.InputStream, result: Gio.AsyncResult) -> None:
            try:
                stream.close_finish(result)
            except Exception as error:
                _debug(error)

        try:
            stream.close_async(PRIORITY, None, closed)
        except Exception as error:
            _debug(error)

    def _value_ready(self, drop: Gdk.Drop, result: Gio.AsyncResult) -> None:
        if self._finished or self._cancellable.is_cancelled():
            return
        decoded = ('empty', '')
        try:
            value = drop.read_value_finish(result)
            if isinstance(value, GObject.Value):
                value = value.get_value()
            if isinstance(value, (Gdk.FileList, Gio.File)):
                files = value.get_files() if isinstance(value, Gdk.FileList) else [value]
                paths: list[str] = []
                for f in files:
                    uri = f.get_uri() if hasattr(f, 'get_uri') else ''
                    if uri and uri.startswith('file://'):
                        paths.extend(parse_uri_list(uri))
                    elif (path := f.get_path()) and '\0' not in path:
                        paths.append(path)
                decoded = 'paths', paths
            elif isinstance(value, Gdk.Texture):
                png = value.save_to_png_bytes()
                if png and 0 < png.get_size() <= IMAGE_MAX_BYTES:
                    decoded = 'image', png.get_data()
            elif isinstance(value, str):
                raw = value.encode('utf-8', errors='replace')
                if len(raw) <= TEXT_MAX_BYTES:
                    decoded = decode_drop_bytes('text/plain', raw)
        except Exception as error:
            _debug(error)
        self._deliver(*decoded)

    def _deliver(self, kind: str, payload: list[str] | bytes | str) -> None:
        if self._finished or self._cancellable.is_cancelled():
            return
        handlers = self._controller._drop_handlers
        try:
            accepted = bool(payload) and kind in handlers and handlers[kind](payload) > 0
        except Exception as error:
            _debug(error)
            accepted = False
        if accepted:
            self._finish(self._action)
            return
        self._try_next()


class DropHubDndController:
    def __init__(
        self,
        is_dragging_out: Callable[[], bool],
        on_drag_hover: Callable[[bool], None],
        on_drop_paths: Callable[[list[str]], int],
        on_drop_image_bytes: Callable[[bytes], int],
        on_drop_text: Callable[[str], int],
        get_drag_items: Callable[[Optional[str]], list[HubItem]],
        on_drag_out_state: Callable[[bool, list[str], bool], None],
        cached_thumb=None,
    ):
        self._cached_thumb = cached_thumb
        self._is_dragging_out = is_dragging_out
        self._on_drag_hover = on_drag_hover
        self._drop_handlers = {
            'paths': on_drop_paths,
            'image': on_drop_image_bytes,
            'text': on_drop_text,
        }
        self._get_drag_items = get_drag_items
        self._on_drag_out_state = on_drag_out_state
        self._active_reads: set[_DropRead] = set()

    def shutdown(self) -> None:
        for read in list(self._active_reads):
            read.cancel(notify_hover=False)
        self._active_reads.clear()

    def attach_drop_target(self, widget: Gtk.Widget) -> Gtk.DropTargetAsync:
        formats = Gdk.ContentFormats.new(list(DROP_MIMES))
        for gtype in DROP_TYPES:
            formats = formats.union(Gdk.ContentFormats.new_for_gtype(gtype))
        target = Gtk.DropTargetAsync.new(formats, DROP_ACTIONS)
        target.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        target.connect('accept', self._accept)
        target.connect('drag-enter', self._drag_enter)
        target.connect('drag-motion', lambda _target, drop, _x, _y: _drop_action(drop))
        target.connect('drag-leave', self._drag_leave)
        target.connect('drop', self._drop)
        widget.add_controller(target)
        return target

    def _accept(self, target: Gtk.DropTargetAsync, drop: Gdk.Drop) -> bool:
        if self._is_dragging_out() or not _drop_action(drop):
            return False
        return next(_drop_attempts(drop.get_formats()), None) is not None

    def _drag_leave(self, _target, _drop):
        # Reading the offered stream may outlive the drag. Finish owns collapse then.
        if not self._active_reads:
            self._on_drag_hover(False)

    def _drag_enter(self, _target, drop: Gdk.Drop, _x: float, _y: float) -> Gdk.DragAction:
        self._on_drag_hover(True)
        return _drop_action(drop)

    def _drop(self, _target, drop: Gdk.Drop, _x: float, _y: float) -> bool:
        action = _drop_action(drop)
        if self._is_dragging_out() or not action:
            self._on_drag_hover(False)
            return False
        _DropRead(drop, action, self).start()
        return True

    def attach_drag_source(self, widget: Gtk.Widget, anchor_id: Optional[str]) -> Gtk.DragSource:
        source = Gtk.DragSource()
        source.set_actions(Gdk.DragAction.COPY)
        ids: list[str] = []
        thumb_path = ''
        icon_name = ''
        active = False

        def prepare(_source, _x, _y):
            nonlocal ids, thumb_path, icon_name
            ids, thumb_path, icon_name = [], '', ''
            payloads = build_drag_payloads(self._get_drag_items(anchor_id))
            providers = []
            if payloads['file_paths']:
                files = [Gio.File.new_for_path(path) for path in payloads['file_paths']]
                providers.append(Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(files)))
                for mime, data in (
                    ('text/uri-list', payloads['uri_list_bytes']),
                    ('x-special/gnome-copied-files', payloads['gnome_copied_bytes']),
                ):
                    providers.append(Gdk.ContentProvider.new_for_bytes(mime, GLib.Bytes.new(data)))
            if payloads['text']:
                providers.append(Gdk.ContentProvider.new_for_value(payloads['text']))
            if not providers:
                return None
            ids = payloads['item_ids']
            thumb_path = payloads['thumb_path']
            icon_name = 'folder-documents-symbolic' if payloads['file_paths'] else 'text-x-generic-symbolic'
            return Gdk.ContentProvider.new_union(providers)

        def drag_begin(source, _drag):
            nonlocal active
            active = True
            self._on_drag_out_state(True, ids.copy(), False)
            if len(ids) > 1 and _drag is not None:
                try:
                    badge = Gtk.Image.new_from_icon_name('folder-documents-symbolic')
                    badge.set_pixel_size(32)
                    badge.add_css_class('hub-drag-count')
                    Gtk.DragIcon.get_for_drag(_drag).set_child(badge)
                    return
                except Exception as error:
                    _debug(error)
            if thumb_path and self._cached_thumb:
                try:
                    pixbuf = self._cached_thumb(thumb_path)
                    if pixbuf is not None:
                        source.set_icon(Gdk.Texture.new_for_pixbuf(pixbuf), 20, 20)
                        return
                except Exception as error:
                    _debug(error)
            display = widget.get_display()
            if display is None:
                return
            theme = Gtk.IconTheme.get_for_display(display)
            icon = theme.lookup_icon(icon_name, None, 32, widget.get_scale_factor(),
                                     widget.get_direction(), Gtk.IconLookupFlags(0))
            source.set_icon(icon, 16, 16)

        def finish_drag(cancelled: bool) -> None:
            nonlocal active, ids, thumb_path, icon_name
            if not active:
                return
            active = False
            finished_ids, ids = ids, []
            thumb_path = icon_name = ''
            self._on_drag_out_state(False, finished_ids, cancelled)

        def drag_cancel(_source, _drag, _reason):
            finish_drag(True)
            return False

        source.connect('prepare', prepare)
        source.connect('drag-begin', drag_begin)
        source.connect('drag-cancel', drag_cancel)
        source.connect('drag-end', lambda _source, drag, _delete_data:
                       finish_drag(drag is not None and not drag.get_selected_action()))
        widget.add_controller(source)
        return source
