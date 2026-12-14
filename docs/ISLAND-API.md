# Liquid Shell Dynamic Island · Open D-Bus API (v1.0)

`Liquid Shell` exposes a lightweight, theme-independent session D-Bus service so **any Linux desktop app, CLI tool, or browser bridge** can display Live Activities, progress bars, lyrics, or interactive cards in the GNOME top bar — with zero polling and automatic crash cleanup.

In addition to explicit D-Bus pushes, Liquid Shell automatically indexes installed `.desktop` applications (matching app icons, localized names, and click-to-launch fallbacks), enriches browser MPRIS streams (Bilibili, YouTube / YouTube Music, NetEase Cloud Music, QQ Music, Spotify, Apple Music, Douyin, Twitch, SoundCloud), and honors per-app notification rules configured in the Liquid Shell Manager (`pinned` / `muted`).

## Service Coordinates

| Field | Value |
| --- | --- |
| Bus | Session D-Bus (`Gio.BusType.SESSION`) |
| Bus Name | `io.github.lbg2002.LiquidShell` |
| Object Path | `/io/github/lbg2002/LiquidShell/Island` |
| Interface | `io.github.lbg2002.LiquidShell.Island` |

---

## Methods

- **`GetApiInfo() -> (infoJson: s)`**  
  Returns JSON describing `apiVersion`, coordinates, and supported `capabilities`.
- **`UpsertActivity(appId: s, payloadJson: s) -> (ok: b)`**  
  Creates or updates the activity owned by `appId`. If the caller exits unexpectedly without `ttlMs`, the activity is automatically cleaned up via D-Bus `NameOwnerChanged`.
- **`ClearActivity(appId: s) -> (ok: b)`**  
  Removes `appId` and emits `ActivityDismissed(appId, "cleared")`.
- **`ListActivities() -> (activitiesJson: s)`**  
  Returns currently registered external D-Bus activities as a JSON array.
- **`SendTestActivity() -> (ok: b)`**  
  Displays a 10-second demo activity card.

## Signals

- **`ActionInvoked(appId: s, actionId: s)`** — Emitted when the user clicks one of the custom action buttons inside the expanded card.
- **`ActivityDismissed(appId: s, reason: s)`** — Emitted when dismissed (`"user"`), cleared (`"cleared"`), expired (`"expired"`), or sender exited (`"owner-gone"`).
- **`AlertReceived(appName: s, title: s, body: s, serial: u)`** — Emitted only when an external caller pushes `UpsertActivity` with `"kind": "alert"` (so external notification forwarders such as smartwatch bridges can listen without duplicating standard `org.freedesktop.Notifications.Notify` alerts).

---

## Payload JSON Schema (`UpsertActivity`)

All fields are optional; provide at least `title`, `lyric`, or `body`:

```json
{
  "kind": "progress",
  "title": "Downloading Ubuntu ISO",
  "subtitle": "Mirror · 42.3 MB/s",
  "body": "2.4 GB / 4.8 GB",
  "progress": 0.5,
  "iconName": "folder-download-symbolic",
  "accentHex": "#63D2FF",
  "sourceLabel": "Downloader",
  "desktopEntry": "org.gnome.Nautilus",
  "priority": 75,
  "ttlMs": 15000,
  "actions": [
    { "id": "pause", "label": "暂停" },
    { "id": "cancel", "label": "取消" }
  ]
}
```

### Enriching an Existing MPRIS Player (e.g. Lyrics + Accent)

Pass `"mprisBusName": "org.mpris.MediaPlayer2.<name>"` (or matching `appId`) so `Liquid Shell` merges your live `lyric`, `nextLyric`, `accentHex`, and `sourceLabel` directly onto the existing MPRIS media card without creating a duplicate card.

---

## Quick Examples

### CLI (`gdbus`)
```bash
gdbus call --session \
  --dest io.github.lbg2002.LiquidShell \
  --object-path /io/github/lbg2002/LiquidShell/Island \
  --method io.github.lbg2002.LiquidShell.Island.UpsertActivity \
  "my-timer" \
  '{"kind":"timer","title":"专注番茄钟","subtitle":"剩余 12:30","progress":0.5,"accentHex":"#30D158","ttlMs":8000}'
```

### Python (`PyGObject`)
```python
import json
from gi.repository import Gio, GLib

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
payload = {
    "kind": "status",
    "title": "构建完成",
    "body": "target/release/app 编译通过",
    "accentHex": "#30D158",
    "ttlMs": 6000,
    "actions": [{"id": "open", "label": "打开目录"}],
}
bus.call_sync(
    "io.github.lbg2002.LiquidShell",
    "/io/github/lbg2002/LiquidShell/Island",
    "io.github.lbg2002.LiquidShell.Island",
    "UpsertActivity",
    GLib.Variant("(ss)", ("build-tool", json.dumps(payload))),
    None,
    Gio.DBusCallFlags.NO_AUTO_START,
    250,
    None,
)
```


## Agent API 1.1 / 2.3
New managed AgentActivity method and AgentRuntime status method; tests validate token ownership, update throttling, expiry cleanup simulation, bounded input, configuration dry run and batch validation. Run a GNOME 50 local session integration test: create/update/finish/clear, expired activity, legacy push, locked/overview control, UI settings and native weather, no modal grab, disable/re-enable and idle resource usage. Cloud bridge and v2.4 interaction not implemented. Candidate only.

## Island Activation API 1.3 (capability `island-activation-v1`)

Opt-in GTK Wayland clients register their own exact window and one user-facing action via the existing UpsertActivity method. Example payload:

```json
{
  "kind": "status", "title": "Restore editor",
  "desktopEntry": "org.example.Editor",
  "actions": [{"id":"restore","label":"展开"}],
  "activation": {"version":1,"actionId":"restore","windowPath":"/org/example/Editor/window/1"}
}
```

Use the actual GTK application's window object path, typically app.get_dbus_object_path() + "/window/" + str(window.get_id()), from the same D-Bus connection that registered the activity. On the user click, subscribe to `DirectActivate(appId:s, actionId:s)` from the Liquid Shell well-known name; show the retained window or open the requested content without issuing duplicate background focus requests. The Shell checks the real GTK app ID, unique bus name and exact window path before activating. The legacy PinPlan UUID/action-state protocol remains supported. There is no public remote focus or arbitrary geometry method. An activity with a protected activation descriptor cannot be overwritten/cleared by another connection. The descriptor is a hint, not authentication by itself; actual window identity is verified in Shell. Clients without the capability use ActionInvoked as before.

Ordinary notification clicks call the original GNOME notification/action once (no second launch or generic window raise). A short passive listener observes only exact source-app focus/map changes and may add a non-reactive clone transition from the island; it never forces a notification to focus a different window. Missing source identity, ambiguous/no focus change, timeout, reduced motion or low-power mode safely skip the transition. System/none modes do not add an island animation; native Shell and application animations remain under system control. No global animation hooks or permanent polling. Configuration: Manager → 通知管理 → 应用唤起与动画, or extension preferences → 应用唤起与动画.
