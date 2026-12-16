"""Explicit local browser setup, no persistent probe or automatic grant."""
import re
import sys
import threading
from pathlib import Path
from gi.repository import Adw, GLib, Gtk

ROOT=Path(__file__).resolve().parents[1]
ORIGIN_ID=re.compile(r"[a-p]{32}\Z")


def browser_origin(value):
    if not isinstance(value,str) or not ORIGIN_ID.fullmatch(value.strip()):
        raise ValueError("Invalid extension ID")
    return "chrome-extension://"+value.strip()+"/"


def diagnostic_label(result):
    component="组件校验通过" if result.get("component")=="verified" else "组件缺失或校验未通过"
    auth=result.get("authorization")
    if auth is None:return component+" · 授权状态未知"
    summary=f'有效配对 {auth["authorized"]}（去重 {auth["match"]}）'
    if auth["pending"]:summary+=f' · 待配对 {auth["pending"]}'
    if auth["expired"] or auth["invalid"]:summary+=f' · 失效 {auth["expired"]+auth["invalid"]}'
    return component+" · "+summary+" · 连接未确认"


class BrowserSetup:
    def __init__(self,center,adapter,name):
        self.center=center
        self.adapter=adapter
        self.name=name
        self.busy=False
        self.dialog=None
        self._view_epoch=0
        self.row=Adw.ActionRow(title="本地组件",subtitle="仅原生安装 · 实验接入")
        box=Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,spacing=6,valign=Gtk.Align.CENTER)
        self.buttons={}
        for key,label in (("install","安装"),("pair","配对"),("check","检查"),("repair","修复"),("revoke","撤权"),("remove","卸载")):
            # Keep the narrow settings layout compact: actions in a popover.
            self.buttons[key]=Gtk.Button(label=label,hexpand=True)
        menu=Gtk.MenuButton(icon_name="view-more-symbolic",valign=Gtk.Align.CENTER,tooltip_text="组件操作")
        pop=Gtk.Popover()
        actions=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=6)
        for key,button in self.buttons.items():
            actions.append(button)
            button.connect("clicked",lambda _w,k=key:(pop.popdown(),self._click(k)))
        for attr in ("top","bottom","start","end"):getattr(actions,"set_margin_"+attr)(8)
        pop.set_child(actions);menu.set_popover(pop);box.append(menu);self.row.add_suffix(box)
        self.menu=menu
        self.sync()

    def sync(self):
        self.menu.set_sensitive(self.center._active and not self.busy)

    def close(self):
        self._view_epoch+=1
        if self.dialog is not None:
            d=self.dialog;self.dialog=None;d.close()

    def _run(self,action,argument=None):
        if not self.center._active or self.busy:return
        self.busy=True;self.sync();self.row.set_subtitle("正在处理")
        epoch=self._view_epoch
        def work():
            try:
                sdk=str(ROOT/"sdk")
                if sdk not in sys.path:sys.path.insert(0,sdk)
                from liquid_island.browser_components import BrowserComponents
                from liquid_island.browser_pairing import BrowserPairing
                if action=="revoke":
                    # Do not depend on an intact native manifest for revocation.
                    result=BrowserPairing().revoke_adapter_local(self.adapter,confirmed=True)
                else:
                    c=BrowserComponents(root=ROOT)
                    if action=="install":
                        result=c.install(self.adapter,argument,confirmed=True,native_verified=True)
                    elif action=="pair":
                        result=c.begin_pairing(self.adapter,confirmed=True,match=argument is True)
                    elif action=="check":
                        # Component integrity and authorization are independent.
                        try:
                            origin=c.verify(self.adapter)
                            component="verified"
                        except (OSError,ValueError,RuntimeError):
                            origin=None;component="unverified"
                        try:status=c.pairing.status_local(self.adapter,origin)
                        except (OSError,ValueError,RuntimeError):status=None
                        result={"component":component,"authorization":status}
                    elif action=="repair":
                        result=c.repair(self.adapter,confirmed=True)
                    elif action=="remove":
                        result=c.remove(self.adapter,confirmed=True)
                    else:raise ValueError()
                ok=True
            except Exception:
                # Never show raw credential-containing exceptions or file paths.
                ok=False;result=None
            GLib.idle_add(self._done,action,ok,result,epoch)
        threading.Thread(target=work,daemon=True).start()

    def _done(self,action,ok,result,epoch=None):
        self.busy=False;self.sync()
        if epoch is not None and epoch!=self._view_epoch:
            self.row.set_subtitle('操作已结束 · 请重新检查状态')
            return GLib.SOURCE_REMOVE
        if not ok:
            self.row.set_subtitle("操作受阻 · 检查原生组件或现有文件")
        elif action=="revoke":
            self.row.set_subtitle("本地撤权已保存 · 运行端待确认")
        elif action=="repair":
            self.row.set_subtitle("组件校验已更新 · 请重新配对" if result["changed"] else "组件无需修复 · 授权未改变")
        elif action=="remove":
            self.row.set_subtitle("组件已移除 · 本地授权已撤销")
        elif action=="install":
            self.row.set_subtitle("组件已安装 · 尚未配对")
        elif action=="check":
            self.row.set_subtitle(diagnostic_label(result))
        elif action=="pair":
            self.row.set_subtitle("配对码已生成 · 等待浏览器")
            if self.center._active:self._show_code(result["code"])
        if self.center._active:self.center.refresh()
        return GLib.SOURCE_REMOVE

    def _new_dialog(self,title,body):
        root=self.center.get_root()
        if not isinstance(root,Gtk.Window):return None
        # Adw.MessageDialog is supported on Ubuntu 24.04 and newer.
        dialog=Adw.MessageDialog(transient_for=root,modal=True,heading=title,body=body)
        self.dialog=dialog
        dialog.add_response("cancel","取消")
        dialog.set_close_response("cancel")
        dialog.set_default_response("cancel")
        return dialog

    def _click(self,action):
        if self.busy or not self.center._active:return
        if action=="check":
            self._run(action);return
        if action=="install":
            if self.center._packaging.get(self.adapter) in ("snap","flatpak-candidate"):
                self.row.set_subtitle("当前沙箱包型未验证 · 不安装代理");return
            d=self._new_dialog("安装 "+self.name+" 本地组件",
                "在 Chrome 中单独加载 integrations/browser/share，再核对扩展 ID。不会安装浏览器、自动授权或覆盖已有文件。" if self.adapter=="page.chrome" else "先用 integrations/browser/build_browser.py 构建对应渠道的未打包扩展，再在浏览器加载并核对 ID 和原生安装渠道。不会安装浏览器、自动授权或覆盖已有文件。")
            if d is None:return
            content=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8)
            firefox=self.adapter=="browser.firefox"
            firefox_id="liquid-bridge-downloads@lbg2002.github.io"
            entry=Gtk.Entry(placeholder_text="固定 Gecko ID" if firefox else "32 位扩展 ID",max_length=80 if firefox else 32)
            if firefox:entry.set_text(firefox_id);entry.set_editable(False)
            check=Gtk.CheckButton(label="已核对扩展来源及原生安装（非 Snap/Flatpak）")
            check.set_wrap(True) if hasattr(check,"set_wrap") else None
            content.append(entry);content.append(check);d.set_extra_child(content)
            d.add_response("confirm","确认安装");d.set_response_enabled("confirm",False)
            def validate(*_):
                d.set_response_enabled("confirm",check.get_active() and (entry.get_text()==firefox_id if firefox else bool(ORIGIN_ID.fullmatch(entry.get_text().strip()))))
            entry.connect("changed",validate);check.connect("toggled",validate)
            def response(_d,choice):
                self.dialog=None
                if choice=="confirm" and check.get_active():
                    try:origin=firefox_id if firefox else browser_origin(entry.get_text())
                    except ValueError:return
                    self._run("install",origin)
            d.connect("response",response);d.present();return
        text={
            "pair":("生成一次性配对码","核对已安装组件的浏览器及扩展来源。代码两分钟有效；默认只读下载状态，授权八小时。可选去重会将完整路径传给本机 Host，转换为会话标记；不会上传网络或授予文件操作权限。"),
            "revoke":("撤销 "+self.name+" 的联动授权？","撤销该浏览器所有配置的配对与待用配对码。不删除下载文件或浏览器扩展。"),
            "repair":("修复 "+self.name+" 本地组件？","仅在 Host 与原清单均完好时更新源码校验记录；如需更新，将撤销旧配对，请重新授权。不会覆盖修改过的文件。"),
            "remove":("移除 "+self.name+" 本地组件？","撤销授权并移除本项目拥有的清单和 Host。保留其他应用文件；被修改的组件不会强制删除。"),
        }
        title,body=text[action]
        if self.adapter=="page.chrome" and action=="pair":body="独立授权网页主动预览。两分钟内在网页分享扩展输入配对码；授权八小时，单次分享最长15秒。不读取历史或授予下载权限。"
        d=self._new_dialog(title,body)
        if d is None:return
        consent=None
        if action=="pair" and self.adapter!="page.chrome":
            consent=Gtk.CheckButton(label="允许在本机按完整路径去重（可选）")
            d.set_extra_child(consent)
        d.add_response("confirm","确认")
        if action!="pair":d.set_response_appearance("confirm",Adw.ResponseAppearance.DESTRUCTIVE)
        def response(_d,choice):
            self.dialog=None
            if choice=="confirm":self._run(action,consent.get_active() if consent is not None else None)
        d.connect("response",response);d.present()

    def _show_code(self,code):
        d=self._new_dialog("一次性配对码","在对应浏览器的 Liquid Bridge 扩展设置页输入此码。两分钟内有效，不要分享给其他应用。")
        if d is None:return
        entry=Gtk.Entry(text=code,editable=False,visibility=True)
        d.set_extra_child(entry)
        def clear(*_):
            entry.set_text("");self.dialog=None
        d.connect("response",clear);d.present()
