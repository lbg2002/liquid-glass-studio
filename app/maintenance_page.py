"""Explicit update and rollback through a one-shot helper after GTK exits."""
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
        actions=Adw.PreferencesGroup(title='安装与回滚',description='请先关闭中转站和智能体。确认后退出设置并禁用扩展；完成后注销重新登录。')
        row=Adw.ActionRow(title='安装已暂存版本')
        self.apply_button=Gtk.Button(label='安装更新',valign=Gtk.Align.CENTER)
        self.apply_button.add_css_class('suggested-action')
        self.apply_button.connect('clicked',lambda *_:self.confirm_switch('apply'))
        row.add_suffix(self.apply_button);actions.add(row)
        row=Adw.ActionRow(title='恢复上一个版本')
        self.rollback_button=Gtk.Button(label='回滚',valign=Gtk.Align.CENTER)
        self.rollback_button.connect('clicked',lambda *_:self.confirm_switch('rollback'))
        row.add_suffix(self.rollback_button);actions.add(row)
        self.result_row=Adw.ActionRow(title='上次维护结果',subtitle='暂无记录')
        actions.add(self.result_row);self.append(actions)
        self.refresh_state()
        instructions=Adw.PreferencesGroup(title='应用更新 / 回滚',description='关闭设置、中转站和本地智能体后，在终端执行。保留当前工作区与用户配置；如有未提交修改则拒绝。')
        for label,cmd in [('禁用扩展','gnome-extensions disable liquid-glass-studio@lbg2002.github.io'),('应用暂存版本','liquid-agent maintenance apply --confirm'),('恢复上一版本','liquid-agent maintenance rollback --confirm')]:
            row=Adw.ActionRow(title=label,subtitle=cmd)
            button=Gtk.Button(icon_name='edit-copy-symbolic',valign=Gtk.Align.CENTER);button.set_tooltip_text('复制命令')
            button.connect('clicked',lambda *_,s=cmd:self.get_clipboard().set(s));row.add_suffix(button);instructions.add(row)
        self.append(instructions)
    def refresh_state(self):
        self.apply_button.set_sensitive(False);self.rollback_button.set_sensitive(False)
        try:
            state=self.manager.status()['state']
            if state:
                self.apply_button.set_sensitive(state['phase']=='staged')
                self.rollback_button.set_sensitive(state['phase'] in ('applied','applying','rolling-back'))
            last=self.manager.last_result()
            if last:self.result_row.set_subtitle(('待完成：' if last.get('pending') else '成功：' if last['ok'] else '失败：')+last['message'])
        except (OSError,ValueError,PolicyError,KeyError) as exc:self.result_row.set_subtitle(str(exc))
    def confirm_switch(self,action):
        if self.busy:return
        try:
            state=self.manager.status()['state']
            if not state:raise PolicyError('没有暂存版本')
            target=state['target']
        except (OSError,ValueError,PolicyError) as exc:self.toast(str(exc));return
        dialog=Adw.MessageDialog(transient_for=self.get_root(),heading='安装更新' if action=='apply' else '恢复上个版本',
            body='请确认已关闭中转站和智能体。将退出设置、禁用扩展并切换版本；不会自动重启 GNOME。完成后重新打开设置查看结果，再注销登录并启用扩展。')
        dialog.add_response('cancel','取消');dialog.add_response('apply','确认并退出');dialog.set_close_response('cancel')
        def response(_,choice):
            if choice!='apply':return
            if self.busy:return
            self.busy=True
            self.apply_button.set_sensitive(False);self.rollback_button.set_sensitive(False)
            self.check.set_sensitive(False);self.stage.set_sensitive(False)
            def finish(process,error):
                self.busy=False
                if error:
                    self.check.set_sensitive(True);self.refresh_state();self.toast(error)
                else:
                    # Retain the child's stdin pipe until the application exits.
                    self._update_process=process
                    self.get_root().get_application().quit()
                return GLib.SOURCE_REMOVE
            def work():
                try:process=self.manager.launch_ui(action,target);error=None
                except (OSError,ValueError,PolicyError) as exc:process=None;error=str(exc)
                GLib.idle_add(finish,process,error)
            threading.Thread(target=work,daemon=True).start()
        dialog.connect('response',response);dialog.present()
    def confirm(self):
        dialog=Adw.MessageDialog(transient_for=self.get_root(),heading='暂存正式版本',body='暂存 '+str(self.reviewed_tag)+'。仅获取该正式标签，不切换当前代码。')
        dialog.add_response('cancel','取消');dialog.add_response('apply','暂存')
        dialog.connect('response',lambda _,choice:self.run('stage') if choice=='apply' else None);dialog.present()
    def run(self,action):
        if self.busy:return
        self.busy=True;self.check.set_sensitive(False);self.stage.set_sensitive(False)
        self.apply_button.set_sensitive(False);self.rollback_button.set_sensitive(False)
        def finish(result,error):
            self.busy=False;self.check.set_sensitive(True)
            if error:self.toast(error)
            elif action=='check':
                self.reviewed_tag=result['latest'] if result['available'] else None
                self.stage.set_sensitive(result['available'])
                self.toast('发现正式版本 '+result['latest'] if result['available'] else '暂无更新的正式版本')
            else:self.toast('已暂存 '+result['tag']+'，可点击安装更新')
            self.refresh_state()
            return GLib.SOURCE_REMOVE
        def work():
            try:result=self.manager.stage(self.reviewed_tag) if action=='stage' else self.manager.check();error=None
            except (OSError,ValueError,PolicyError) as exc:result=None;error=str(exc)
            GLib.idle_add(finish,result,error)
        threading.Thread(target=work,daemon=True).start()
