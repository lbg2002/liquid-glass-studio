"""Explicit release checking and staging; no automatic checkout switch in GTK."""
import threading
from gi.repository import Adw,Gtk,GLib
from liquid_island.maintenance import Maintenance
from liquid_island.policy import PolicyError
class MaintenancePage(Gtk.Box):
    def __init__(self,toast):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=18)
        self.toast=toast;self.manager=Maintenance();self.busy=False;self.reviewed_tag=None
        group=Adw.PreferencesGroup(title='关于 Liquid Shell',description='仅主动检查正式版本；候选版本不会自动安装')
        self.row=Adw.ActionRow(title='当前版本')
        try:self.row.set_subtitle(self.manager.current_version())
        except (OSError,ValueError,PolicyError):self.row.set_subtitle('无法读取版本')
        group.add(self.row)
        row=Adw.ActionRow(title='检查正式更新',subtitle='通过 GitHub 查询，不进行后台轮询')
        self.check=Gtk.Button(label='检查更新',valign=Gtk.Align.CENTER);self.check.connect('clicked',lambda *_:self.run('check'));row.add_suffix(self.check);group.add(row)
        row=Adw.ActionRow(title='暂存正式更新',subtitle='获取明确版本，不修改当前运行代码')
        self.stage=Gtk.Button(label='暂存更新',valign=Gtk.Align.CENTER);self.stage.set_sensitive(False);self.stage.connect('clicked',lambda *_:self.confirm());row.add_suffix(self.stage);group.add(row)
        self.append(group)
        instructions=Adw.PreferencesGroup(title='应用更新 / 回滚',description='关闭设置、中转站和本地智能体后，在终端执行。保留当前工作区与用户配置；如有未提交修改则拒绝。')
        for label,cmd in [('禁用扩展','gnome-extensions disable liquid-glass-studio@lbg2002.github.io'),('应用暂存版本','liquid-agent maintenance apply --confirm'),('恢复上一版本','liquid-agent maintenance rollback --confirm')]:
            row=Adw.ActionRow(title=label,subtitle=cmd)
            button=Gtk.Button(icon_name='edit-copy-symbolic',valign=Gtk.Align.CENTER);button.set_tooltip_text('复制命令')
            button.connect('clicked',lambda *_,s=cmd:self.get_clipboard().set(s));row.add_suffix(button);instructions.add(row)
        self.append(instructions)
    def confirm(self):
        dialog=Adw.MessageDialog(transient_for=self.get_root(),heading='暂存正式版本',body='暂存 '+str(self.reviewed_tag)+'。仅获取该正式标签，不切换当前代码。')
        dialog.add_response('cancel','取消');dialog.add_response('apply','暂存')
        dialog.connect('response',lambda _,choice:self.run('stage') if choice=='apply' else None);dialog.present()
    def run(self,action):
        if self.busy:return
        self.busy=True;self.check.set_sensitive(False);self.stage.set_sensitive(False)
        def finish(result,error):
            self.busy=False;self.check.set_sensitive(True)
            if error:self.toast(error)
            elif action=='check':
                self.reviewed_tag=result['latest'] if result['available'] else None
                self.stage.set_sensitive(result['available'])
                self.toast('发现正式版本 '+result['latest'] if result['available'] else '暂无更新的正式版本')
            else:self.toast('已暂存 '+result['tag']+'，请按下方命令应用')
            return GLib.SOURCE_REMOVE
        def work():
            try:result=self.manager.stage(self.reviewed_tag) if action=='stage' else self.manager.check();error=None
            except (OSError,ValueError,PolicyError) as exc:result=None;error=str(exc)
            GLib.idle_add(finish,result,error)
        threading.Thread(target=work,daemon=True).start()
