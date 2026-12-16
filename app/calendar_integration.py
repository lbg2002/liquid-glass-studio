"""Explicit, one-shot EDS source enumeration. No calendar client or write API."""
from gi.repository import Gio, GLib

KEY="island-bridge-calendar-sources"
def valid_uid(value):
    return isinstance(value,str) and 0<len(value)<=512 and not any(c in value for c in ("\0","\n","\r"))
def selected_sources(rows,selected):
    allowed={row["uid"] for row in rows if valid_uid(row.get("uid"))}
    if len(selected)>64 or not all(valid_uid(v) and v in allowed for v in selected):
        raise ValueError("Unverified calendar source")
    return sorted(set(selected))
def list_calendars(cancellable=None):
    import gi
    gi.require_version("EDataServer","1.2")
    from gi.repository import EDataServer
    registry=EDataServer.SourceRegistry.new_sync(cancellable)
    sources=registry.list_enabled(EDataServer.SOURCE_EXTENSION_CALENDAR)
    if len(sources)>64:raise ValueError("Too many calendar sources")
    result=[]
    for source in sources:
        uid=source.get_uid()
        if valid_uid(uid):
            result.append({"uid":uid,"name":str(source.get_display_name() or "日历")[:128]})
    return sorted(result,key=lambda r:(r["name"].casefold(),r["uid"]))
def open_calendar():
    # User-clicked native entry only. No arbitrary URI, event ID or command.
    for desktop in ("org.gnome.Calendar.desktop","org.gnome.Evolution.desktop"):
        try:
            app=Gio.DesktopAppInfo.new(desktop)
            if app and app.get_id()==desktop:
                return bool(app.launch([],None))
        except (GLib.Error,TypeError):continue
    return False
