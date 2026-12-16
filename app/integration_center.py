"""Opt-in integration preferences. No credentials or persistent probes in the UI."""
import json
from gi.repository import Adw, Gio, GLib, Gtk

BUS="io.github.lbg2002.LiquidShell"
PATH="/io/github/lbg2002/LiquidShell/Island"
IFACE=BUS+".Island"
KEYS=("island-bridge-enabled","island-bridge-adapters","island-bridge-power","island-bridge-prefs")
APPS=(
    ("browser.chrome","Google Chrome",("google-chrome.desktop",)),
    ("page.chrome","Chrome 网页分享",("google-chrome.desktop",)),
    ("browser.chromium","Chromium",("chromium.desktop","chromium-browser.desktop","chromium_chromium.desktop","org.chromium.Chromium.desktop")),
    ("browser.edge","Microsoft Edge",("microsoft-edge.desktop","microsoft-edge-stable.desktop","com.microsoft.Edge.desktop")),
    ("browser.firefox","Firefox",("firefox.desktop","firefox_firefox.desktop","org.mozilla.firefox.desktop")),
)
POWER=("auto","balanced","battery","eco")
LABELS=("跟随系统","均衡","电池优先","极致省电")

def decode_status(raw):
    if not isinstance(raw,str) or len(raw.encode("utf-8"))>16384:
        return None
    try:
        doc=json.loads(raw)
    except (ValueError,TypeError):
        return None
    if not isinstance(doc,dict) or type(doc.get("protocol")) is not int or doc["protocol"]!=1 or type(doc.get("enabled")) is not bool:
        return None
    for key,maximum in (("sessions",8),("challenges",8),("active",64)):
        if type(doc.get(key)) is not int or not 0<=doc[key]<=maximum:
            return None
    result={k:doc[k] for k in ("protocol","enabled","sessions","challenges","active")}
    if not result["enabled"] and doc.get("reason")=="helper-unavailable":result["reason"]="helper-unavailable"
    return result

def read_prefs(raw):
    try:
        if len(raw.encode("utf-8"))>16384:return None
        doc=json.loads(raw)
        if doc=={}:return {"v":1,"apps":{}}
        if not isinstance(doc,dict) or set(doc)!={"v","apps"} or type(doc["v"]) is not int or doc["v"]!=1 or not isinstance(doc["apps"],dict):return None
        for key,p in doc["apps"].items():
            if key not in {a[0] for a in APPS} or not isinstance(p,dict):return None
            for k,v in p.items():
                if not (k in ("visible","notify") and type(v) is bool) and not (k=="power" and v in POWER):return None
        return doc
    except (ValueError,TypeError,AttributeError):
        return None

def find_desktop_app(ids):
    for id_ in ids:
        try:
            app=Gio.DesktopAppInfo.new(id_)
        except (TypeError,GLib.Error):
            # PyGObject can raise when a nullable constructor returns NULL.
            continue
        if app is not None:return app
    return None

class IntegrationCenter(Gtk.Box):
    def __init__(self,settings,toast=lambda _:None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=18)
        self.settings=settings
        self.toast=toast
        self._active=False
        self._syncing=False
        self._watch=0
        self._change=0
        self._cancel=None
        self._revision=0
        self._owner=None
        self._connection=None
        self._status=None
        self._online="未检测"
        self._apps={}
        self._installed={}
        self._packaging={}
        self._setups={}
        self._visibility={}
        schema=settings.props.settings_schema
        self._supported=all(schema.has_key(k) for k in KEYS)
        group=Adw.PreferencesGroup(title="应用联动")
        self.append(group)
        self.master=Adw.SwitchRow(title="启用应用联动",subtitle="仅控制新增联动，不改变原生通知和下载监控")
        self.master.connect("notify::active",self._toggle_master)
        group.add(self.master)
        self.summary=Adw.ActionRow(title="连接状态",subtitle="未检测")
        self.refresh_button=Gtk.Button(icon_name="view-refresh-symbolic",valign=Gtk.Align.CENTER,tooltip_text="刷新桌面状态")
        self.refresh_button.connect("clicked",lambda *_:self.refresh())
        self.summary.add_suffix(self.refresh_button)
        group.add(self.summary)
        self.power=Adw.ComboRow(title="更新策略",model=Gtk.StringList.new(LABELS))
        self.power.connect("notify::selected",self._change_power)
        group.add(self.power)
        self.search=Gtk.SearchEntry(placeholder_text="搜索应用")
        self.search.connect("search-changed",self._filter)
        self.append(self.search)
        browsers=Adw.PreferencesGroup(title="浏览器")
        self.append(browsers)
        for key,name,desktop_ids in APPS:
            row=Adw.ExpanderRow(title=name,subtitle="未检测")
            icon=Gtk.Image.new_from_icon_name("web-browser-symbolic")
            row.add_prefix(icon)
            toggle=Gtk.Switch(valign=Gtk.Align.CENTER)
            toggle.connect("notify::active",lambda w,_p,k=key:self._select(k,w.get_active()))
            row.add_suffix(toggle)
            detail=Adw.SwitchRow(title="显示主动网页预览（实验）" if key=="page.chrome" else "显示真实下载进度（实验）",subtitle="独立授权 · 最长15秒 · 不读取网页正文" if key=="page.chrome" else "独立卡片；未授权关联时可能与目录提示同时出现")
            detail.connect("notify::active",lambda w,_p,k=key:self._visible(k,w.get_active()))
            self._visibility[key]=detail
            row.add_row(detail)
            from browser_setup import BrowserSetup
            setup=BrowserSetup(self,key,name)
            self._setups[key]=setup
            row.add_row(setup.row)
            cap=Adw.ComboRow(title="应用更新策略",model=Gtk.StringList.new(LABELS))
            cap.connect("notify::selected",lambda w,_p,k=key:self._app_power(k,w.get_selected()))
            row.add_row(cap)
            browsers.add(row)
            self._apps[key]=(row,toggle,cap,icon,desktop_ids)
        native=Adw.PreferencesGroup(title="系统原生联动")
        self.append(native)
        for title,subtitle in (
            ("系统通知","沿用通知管理设置"),
            ("媒体播放","沿用 MPRIS 功能设置"),
            ("系统日历","沿用现有日历功能设置"),
            ("文件中转站","沿用现有文件中转站设置"),
        ):
            native.add(Adw.ActionRow(title=title,subtitle=subtitle))
        self.system_tasks=Adw.SwitchRow(title="软件事务进度（实验）",subtitle="仅观察当前用户已运行的 PackageKit 事务")
        self.system_tasks.connect("notify::active",lambda w,_:self.settings.set_boolean("island-bridge-system-tasks",w.get_active()) if not self._syncing and self.settings.props.settings_schema.has_key("island-bridge-system-tasks") else None)
        native.add(self.system_tasks)
        self.calendar_shared=Adw.SwitchRow(title="共享日历提醒（实验）",subtitle="仅在原日历功能开启时生效 · 不修改日期菜单范围")
        self.calendar_shared.connect("notify::active",self._calendar_toggle)
        native.add(self.calendar_shared)
        self.calendar_sources=Adw.ActionRow(title="日历来源",subtitle="未选择 · 不读取共享事件")
        self.calendar_select=Gtk.Button(label="选择",valign=Gtk.Align.CENTER)
        self.calendar_select.connect("clicked",self._select_calendar_sources)
        self.calendar_sources.add_suffix(self.calendar_select);native.add(self.calendar_sources)
        launch=Adw.ActionRow(title="原生日历")
        button=Gtk.Button(label="打开",valign=Gtk.Align.CENTER)
        def open_native(*_):
            from calendar_integration import open_calendar
            if not open_calendar():self.toast("未找到可用的原生日历")
        button.connect("clicked",open_native);launch.add_suffix(button);native.add(launch)
        self._calendar_cancel=None;self._calendar_dialog=None
        self._sync()

    def _select_calendar_sources(self,*_):
        if not self._active or self._calendar_cancel is not None:return
        import threading
        from calendar_integration import KEY,list_calendars,selected_sources
        cancel=self._calendar_cancel=Gio.Cancellable()
        self.calendar_select.set_sensitive(False)
        self.calendar_sources.set_subtitle("正在读取来源")
        def done(rows):
            if self._calendar_cancel is not cancel:return GLib.SOURCE_REMOVE
            self._calendar_cancel=None;self._sync()
            if not self._active:return GLib.SOURCE_REMOVE
            if rows is None:
                self.toast("日历来源不可用 · 保留原设置");return GLib.SOURCE_REMOVE
            root=self.get_root()
            if not isinstance(root,Gtk.Window):return GLib.SOURCE_REMOVE
            dialog=Adw.MessageDialog(transient_for=root,modal=True,heading="选择共享日历",body="仅显示选中来源的通用提醒。不修改任何日历事件。")
            self._calendar_dialog=dialog
            box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
            existing=set(self.settings.get_strv(KEY))
            checks=[]
            for row in rows:
                check=Gtk.CheckButton(label=row["name"],active=row["uid"] in existing)
                box.append(check);checks.append((row["uid"],check))
            scroll=Gtk.ScrolledWindow(min_content_height=100,max_content_height=260,propagate_natural_height=True)
            scroll.set_child(box);dialog.set_extra_child(scroll)
            dialog.add_response("cancel","取消");dialog.add_response("save","保存")
            dialog.set_default_response("cancel");dialog.set_close_response("cancel")
            def response(_d,choice):
                self._calendar_dialog=None
                if choice=="save" and self._active:
                    values=selected_sources(rows,[uid for uid,check in checks if check.get_active()])
                    self.settings.set_strv(KEY,values)
            dialog.connect("response",response);dialog.present()
            return GLib.SOURCE_REMOVE
        def worker():
            try:rows=list_calendars(cancel)
            except Exception:rows=None
            GLib.idle_add(done,rows)
        threading.Thread(target=worker,daemon=True).start()

    def _calendar_toggle(self,row,*_):
        if not self._syncing and self.settings.props.settings_schema.has_key("island-bridge-calendar-shared"):
            self.settings.set_boolean("island-bridge-calendar-shared",row.get_active())

    def _prefs(self):
        return read_prefs(self.settings.get_string(KEYS[3])) if self._supported else None

    def _sync(self,*_):
        self._syncing=True
        try:
            s=self.settings
            prefs=self._prefs()
            enabled=self._supported and s.get_boolean(KEYS[0])
            ids=list(s.get_strv(KEYS[1])) if self._supported else []
            valid=prefs is not None and len(ids)<=32 and all(k in self._apps for k in ids)
            self.master.set_sensitive(self._supported and (valid or enabled))
            self.master.set_active(enabled)
            self.power.set_sensitive(enabled and valid)
            self.refresh_button.set_sensitive(self._active)
            tasks_supported=s.props.settings_schema.has_key('island-bridge-system-tasks')
            self.system_tasks.set_sensitive(tasks_supported and enabled)
            self.system_tasks.set_active(tasks_supported and s.get_boolean('island-bridge-system-tasks'))
            calendar_supported=s.props.settings_schema.has_key('island-bridge-calendar-shared')
            self.calendar_shared.set_sensitive(calendar_supported and enabled)
            self.calendar_shared.set_active(calendar_supported and s.get_boolean('island-bridge-calendar-shared'))
            sources_supported=s.props.settings_schema.has_key('island-bridge-calendar-sources')
            n=len(s.get_strv('island-bridge-calendar-sources')) if sources_supported else 0
            self.calendar_sources.set_subtitle(f'已选择 {n} 个来源' if n else '未选择 · 不读取共享事件')
            self.calendar_select.set_sensitive(self._active and enabled and sources_supported and self._calendar_cancel is None)
            if self._supported:
                value=s.get_string(KEYS[2])
                self.power.set_selected(POWER.index(value) if value in POWER else 0)
            for key,(row,toggle,cap,icon,desktop_ids) in self._apps.items():
                toggle.set_active(key in ids)
                toggle.set_sensitive(enabled and valid)
                cap.set_sensitive(enabled and valid and key in ids)
                app_power=(prefs or {}).get("apps",{}).get(key,{}).get("power","auto")
                cap.set_selected(POWER.index(app_power))
                self._visibility[key].set_active((prefs or {}).get("apps",{}).get(key,{}).get("visible") is True)
                self._visibility[key].set_sensitive(enabled and valid and key in ids)
                if not self._supported:label="需更新组件"
                elif not valid:label="配置无效 · 已阻断"
                elif not enabled or key not in ids:label="已关闭"
                elif not self._installed.get(key):label="未发现原生桌面入口"
                elif self._packaging.get(key) in ("snap","flatpak-candidate"):label="沙箱包型 · 仅保留文件监控（未验证）"
                else:label="已选用 · 原生候选，需实际验证"
                row.set_subtitle(label)
                self._setups[key].sync()
            if not self._supported:
                summary="需更新组件"
            elif not valid:
                summary="配置无效 · 新联动已阻断"
            elif self._status is None:
                summary=self._online
            elif not self._status["enabled"]:
                summary="外部通道未开放 · 缺少本地 Host 组件" if self._status.get("reason")=="helper-unavailable" else "外部通道未开放"
            else:
                summary=f'通道可用 · {self._status["sessions"]} 个会话 · {self._status["active"]} 个活动（未认证的汇总）'
            self.summary.set_subtitle(summary)
        finally:self._syncing=False

    def _toggle_master(self,w,*_):
        if not self._syncing and self._supported:
            self.settings.set_boolean(KEYS[0],w.get_active())

    def _select(self,key,active):
        if self._syncing or not self._supported or self._prefs() is None:return
        ids=self.settings.get_strv(KEYS[1])
        if any(k not in self._apps for k in ids):return
        ids=set(ids)
        if active:ids.add(key)
        else:ids.discard(key)
        self.settings.set_strv(KEYS[1],sorted(ids))

    def _change_power(self,w,*_):
        index=w.get_selected()
        if not self._syncing and self._supported and index<len(POWER):
            self.settings.set_string(KEYS[2],POWER[index])

    def _visible(self,key,value):
        if self._syncing or not self._supported:return
        prefs=self._prefs()
        if prefs is None:return
        prefs["apps"].setdefault(key,{})["visible"]=bool(value)
        self.settings.set_string(KEYS[3],json.dumps(prefs,separators=(",",":")))

    def _app_power(self,key,index):
        if self._syncing or index>=len(POWER):return
        prefs=self._prefs()
        if prefs is None:return
        prefs["apps"].setdefault(key,{})["power"]=POWER[index]
        self.settings.set_string(KEYS[3],json.dumps(prefs,separators=(",",":")))

    def _filter(self,*_):
        query=self.search.get_text().casefold().strip()
        for key,(row,_toggle,_cap,_icon,ids) in self._apps.items():
            row.set_visible(not query or query in (row.get_title()+" "+key+" "+" ".join(ids)+" 浏览器").casefold())

    def _cancel_probe(self):
        self._revision+=1
        if self._cancel is not None:
            self._cancel.cancel()
            self._cancel=None

    def set_active(self,active):
        active=bool(active)
        if self._active==active:return
        self._active=active
        if not active:
            self._cancel_probe()
            for setup in self._setups.values():setup.close()
            if self._calendar_cancel is not None:self._calendar_cancel.cancel();self._calendar_cancel=None
            if self._calendar_dialog is not None:self._calendar_dialog.close();self._calendar_dialog=None
            if self._watch:Gio.bus_unwatch_name(self._watch);self._watch=0
            if self._change:self.settings.disconnect(self._change);self._change=0
            self._owner=self._connection=self._status=None
            self._online="未检测"
            self._sync()
            return
        for key,(_row,_toggle,_cap,icon,ids) in self._apps.items():
            app=find_desktop_app(ids)
            self._installed[key]=app is not None
            from browser_packaging import classify
            self._packaging[key]=classify(key,app.get_id() or '',app.get_commandline() or '') if app else 'unknown'
            if app and app.get_icon():icon.set_from_gicon(app.get_icon())
        self._change=self.settings.connect("changed",self._sync)
        self._watch=Gio.bus_watch_name(Gio.BusType.SESSION,BUS,Gio.BusNameWatcherFlags.NONE,self._appeared,self._vanished)
        self._sync()

    def _appeared(self,connection,_name,owner):
        if not self._active:return
        self._connection,self._owner=connection,owner
        self.refresh()

    def _vanished(self,*_):
        if not self._active:return
        self._cancel_probe()
        self._owner=self._connection=self._status=None
        self._online="灵动岛未运行"
        self._sync()

    def refresh(self):
        if not self._active:return
        self._cancel_probe()
        self._status=None
        if not self._owner or self._connection is None:
            self._online="灵动岛未运行"
            self._sync()
            return
        self._online="正在检测"
        self._sync()
        revision=self._revision
        cancel=self._cancel=Gio.Cancellable()
        def done(connection,result):
            if not self._active or self._revision!=revision:return
            self._cancel=None
            try:
                raw=connection.call_finish(result).unpack()[0]
                self._status=decode_status(raw)
                self._online="协议不可用" if self._status is None else "已检测"
            except GLib.Error:
                self._status=None
                self._online="状态不可用 · 可保留原下载监控"
            self._sync()
        self._connection.call(self._owner,PATH,IFACE,"GetBridgeStatus",None,GLib.VariantType.new("(s)"),
                              Gio.DBusCallFlags.NO_AUTO_START,5000,cancel,done)
