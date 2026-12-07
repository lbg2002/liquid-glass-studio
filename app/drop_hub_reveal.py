"""Reveal a local file via the standard file-manager D-Bus interface."""
import os
from gi.repository import Gio, GLib

def containing_directory(path):
    if not isinstance(path,str) or not os.path.isabs(path) or '\0' in path:return None
    return os.path.dirname(os.path.normpath(path)) or '/'

def reveal_file(path,on_error):
    parent=containing_directory(path)
    if parent is None:
        on_error('无效的文件路径');return
    file=Gio.File.new_for_path(path)
    directory=Gio.File.new_for_path(parent)
    def fallback():
        def opened(_source,result,*_args):
            try:Gio.AppInfo.launch_default_for_uri_finish(result)
            except GLib.Error:on_error('无法打开所在文件夹')
        try:Gio.AppInfo.launch_default_for_uri_async(directory.get_uri(),None,None,opened)
        except (GLib.Error,TypeError):on_error('无法打开所在文件夹')
    def finished(connection,result,*_args):
        try:connection.call_finish(result)
        except GLib.Error:fallback()
    def bus_ready(_source,result,*_args):
        try:
            conn=Gio.bus_get_finish(result)
            conn.call('org.freedesktop.FileManager1','/org/freedesktop/FileManager1',
                      'org.freedesktop.FileManager1','ShowItems',
                      GLib.Variant('(ass)',([file.get_uri()],'')),None,
                      Gio.DBusCallFlags.NONE,2000,None,finished)
        except (GLib.Error,TypeError):fallback()
    try:Gio.bus_get(Gio.BusType.SESSION,None,bus_ready)
    except (GLib.Error,TypeError):fallback()
