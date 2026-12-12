"""Native GTK/Adwaita owner-side agent management. No background service."""
from datetime import datetime
from pathlib import Path
import sys
import threading
from gi.repository import Adw, Gtk, GLib
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sdk'))
from liquid_island.policy import GrantStore, PolicyError
from liquid_island.monitor import AgentMonitor
from liquid_island.integrations import Integrations
from liquid_island.hook_install import HookInstall

SCOPE_LABELS={
    'display':'通知、进度与卡片','interact':'提问与接收回复','weather.read':'读取天气',
    'weather.refresh':'刷新天气','config.read':'读取外观配置','config.write':'修改外观配置','view':'展开或收纳灵动岛','hooks':'自动任务状态联动（可选）',
}
OP_LABELS={'capabilities':'能力查询','weather':'读取天气','refresh_weather':'刷新天气','config_get':'读取配置','config_set':'配置请求（含预演）','view':'灵动岛视图','notify':'通知','activity':'创建活动','update':'更新活动','finish':'完成活动','card':'卡片','ask':'交互请求','result':'读取交互结果','clear':'清除活动','connect':'启动 MCP','disconnect':'退出 MCP','grant':'授权','revoke':'撤销授权','hook_start':'任务开始（Hook）','hook_stop':'任务结束（Hook）'}
STATUS_LABELS={'ok':'完成','denied':'拒绝','failed':'失败','started':'启动','closed':'结束'}
def date_text(value):
    try:return datetime.fromtimestamp(value).strftime('%m-%d %H:%M')
    except (ValueError,OSError,OverflowError,TypeError):return '—'

class AgentCenter(Gtk.Box):
    def __init__(self,toast,store=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=18)
        self.toast=toast;self.store=store or GrantStore();self.monitor=AgentMonitor(self.store)
        self._grant_rows=[];self._session_rows=[];self._event_rows=[]
        top=Adw.PreferencesGroup(title='智能体管理',description='本地 MCP 按需启动 · 默认无授权')
        self.summary=Adw.ActionRow(title='授权与连接',subtitle='打开页面或点击刷新查看状态')
        refresh=Gtk.Button(icon_name='view-refresh-symbolic',valign=Gtk.Align.CENTER)
        refresh.set_tooltip_text('刷新状态');refresh.connect('clicked',lambda *_:self.refresh())
        self.summary.add_suffix(refresh);top.add(self.summary);self.append(top)
        self.integrations=Integrations(store=self.store)
        self.integration_group=Adw.PreferencesGroup(title='本地智能体集成',description='本地 MCP 环境可按需安装；先预览路径，再配置智能体。授权独立管理。')
        self.integration_rows=[];self.append(self.integration_group)
        self._runtime_busy=False
        self.grants=Adw.PreferencesGroup(title='授权档案');self.append(self.grants)
        form=Adw.PreferencesGroup(title='新增 / 更新授权')
        self.name=Adw.EntryRow(title='智能体名称（英文 ID）')
        form.add(self.name)
        self.scope_checks={}
        for scope,title in SCOPE_LABELS.items():
            row=Adw.ActionRow(title=title,subtitle=scope)
            check=Gtk.CheckButton(valign=Gtk.Align.CENTER)
            row.add_suffix(check);row.set_activatable_widget(check);form.add(row)
            self.scope_checks[scope]=check
        duration=Adw.ActionRow(title='有效期（小时）',subtitle='0 = 长期授权，直到撤销；其余 1–168 小时')
        self.hours=Gtk.SpinButton.new_with_range(0,168,1);self.hours.set_value(8);self.hours.set_valign(Gtk.Align.CENTER)
        duration.add_suffix(self.hours);form.add(duration)
        replace=Adw.ActionRow(title='替换已有授权',subtitle='替换后旧会话失效')
        self.replace=Gtk.CheckButton(valign=Gtk.Align.CENTER)
        replace.add_suffix(self.replace);replace.set_activatable_widget(self.replace);form.add(replace)
        apply=Gtk.Button(label='应用授权',valign=Gtk.Align.CENTER);apply.add_css_class('suggested-action')
        apply.connect('clicked',lambda *_:self.apply())
        action=Adw.ActionRow(title='保存授权');action.add_suffix(apply);form.add(action);self.append(form)
        self.sessions=Adw.PreferencesGroup(title='本地 MCP 进程',description='本地 MCP 进程按需运行')
        self.append(self.sessions)
        self.events=Adw.PreferencesGroup(title='最近操作',description='仅记录时间、档案、操作和结果；不保存消息或回复')
        self.append(self.events)
        cleanup=Adw.ActionRow(title='清空本地操作记录')
        clear=Gtk.Button(label='清空记录',valign=Gtk.Align.CENTER);clear.add_css_class('destructive-action')
        clear.connect('clicked',lambda *_:self.clear_history())
        cleanup.add_suffix(clear);self.events.add(cleanup)
        # No timer: refresh on entry/explicit action.
    def _row(self,title,subtitle):
        row=Adw.ActionRow(title=title,subtitle=subtitle)
        if hasattr(row,'set_use_markup'):row.set_use_markup(False)
        return row
    def _reset(self,group,rows):
        for row in rows:group.remove(row)
        rows.clear()
    def apply(self):
        try:
            selected=[s for s,c in self.scope_checks.items() if c.get_active()]
            data=self.store.grant(self.name.get_text().strip(),selected,self.hours.get_value_as_int(),self.replace.get_active())
            self.monitor.safe_record(data['profile'],'grant','ok')
            self.replace.set_active(False)
            self.toast('授权已保存')
            self.refresh()
        except (PolicyError,OSError,ValueError) as error:self.toast('授权失败：'+str(error))
    def revoke(self,profile):
        try:
            if self.store.revoke(profile):
                self.monitor.safe_record(profile,'revoke','ok');self.toast('已撤销 '+profile)
            self.refresh()
        except (PolicyError,OSError,ValueError) as error:self.toast('撤销失败：'+str(error))
    def edit_grant(self,data):
        self.name.set_text(data['profile'])
        for scope,check in self.scope_checks.items():check.set_active(scope in data['scopes'])
        self.replace.set_active(True)
        self.toast('已填入权限；点击应用后才会替换')
    def clear_history(self):
        try:self.monitor.clear();self.refresh();self.toast('操作记录已清空')
        except (PolicyError,OSError,ValueError) as error:self.toast('清理失败：'+str(error))
    def _integration_preview(self,host,remove=False,mode=None):
        try:plan=self.integrations.plan(host,mode)
        except (OSError,ValueError,PolicyError) as error:self.toast(str(error));return
        detail=('Skill: '+plan['skill']+'\nMCP: '+plan['config']+'\n'+('仅删除本程序管理的内容，不自动撤销授权。' if remove else '不自动授予权限。DSH 需要将生成的片段导入实际 Profile。'))
        detail+='\n运行方式：'+plan['mode']+'（Lite 为实验性，无需额外 MCP SDK）'
        dialog=Adw.MessageDialog(transient_for=self.get_root(),heading='卸载集成' if remove else '配置 '+plan['name'],body=detail)
        dialog.add_response('cancel','取消');dialog.add_response('apply','确认');dialog.set_close_response('cancel')
        def response(_dialog,choice):
            if choice!='apply':return
            try:
                self.integrations.apply(host,remove=remove,mode=mode)
                if not remove:
                    self.name.set_text(host)
                    self.replace.set_active(False)
                    for key,check in self.scope_checks.items():check.set_active(key in plan['defaultScopes'])
                self.toast('集成已更新；请检查授权并重启智能体');self.refresh()
            except (OSError,ValueError,PolicyError) as error:self.toast('集成失败：'+str(error))
        dialog.connect('response',response);dialog.present()
    def _test_integration(self,host,button):
        button.set_sensitive(False)
        def done(message):
            button.set_sensitive(True);self.toast(message)
            return GLib.SOURCE_REMOVE
        def run():
            try:
                result=self.integrations.probe(host)
                message='握手通过，尚未验证宿主显示 · '+str(result.get('transport',''))+' · '+str(result.get('toolCount',0))+' 个工具'
            except (OSError,ValueError,PolicyError) as error:message='测试失败：'+str(error)
            GLib.idle_add(done,message)
        threading.Thread(target=run,daemon=True).start()
    def _install_runtime(self,button):
        if self._runtime_busy:return
        dialog=Adw.MessageDialog(transient_for=self.get_root(),heading='安装本地 MCP 环境',body='将在独立目录创建 Python 虚拟环境并通过 pip 下载固定版本依赖。不会修改现有环境、自动授权或启动常驻服务。')
        dialog.add_response('cancel','取消');dialog.add_response('install','安装');dialog.set_close_response('cancel')
        def response(_dialog,choice):
            if choice!='install' or self._runtime_busy:return
            self._runtime_busy=True;button.set_sensitive(False)
            def done(message):
                self._runtime_busy=False;self.toast(message);self.refresh();return GLib.SOURCE_REMOVE
            def run():
                try:
                    self.integrations.install_runtime();message='MCP 环境已就绪；对已安装智能体点击修复 / 升级'
                except (OSError,ValueError,PolicyError) as error:message='安装失败：'+str(error)
                GLib.idle_add(done,message)
            threading.Thread(target=run,daemon=True).start()
        dialog.connect('response',response);dialog.present()
    def _hook_preview(self,host,remove):
        manager=HookInstall(self.integrations)
        try:status=manager.status(host)
        except (OSError,ValueError,PolicyError) as error:self.toast(str(error));return
        dialog=Adw.MessageDialog(transient_for=self.get_root(),heading='卸载自动联动' if remove else '启用自动联动',body=status['path']+'\n仅管理本程序添加的事件。需要 display 与 hooks 授权；Codex 仍需在 /hooks 手动信任。')
        dialog.add_response('cancel','取消');dialog.add_response('apply','确认');dialog.set_close_response('cancel')
        renew=Gtk.CheckButton(label='长任务续期（可选，工具事件触发）')
        renew.set_active(status.get('renew',False))
        if not remove:dialog.set_extra_child(renew)
        def response(_dialog,choice):
            if choice!='apply':return
            try:
                manager.apply(host,remove=remove,renew=renew.get_active() if not remove else None);self.toast('配置已更新，请重新加载智能体');self.refresh()
            except (OSError,ValueError,PolicyError) as error:self.toast(str(error))
        dialog.connect('response',response);dialog.present()
    def _refresh_integrations(self):
        self._reset(self.integration_group,self.integration_rows)
        try:
            runtime=self.integrations.runtime_status()
            text='直接 Gio 环境已就绪' if runtime['managedReady'] else '旧环境可兼容使用' if runtime['legacyPresent'] else '尚未安装'
            row=self._row('本地 MCP 运行环境',text)
            if not runtime['managedReady']:
                button=Gtk.Button(label='安装环境',valign=Gtk.Align.CENTER)
                button.set_sensitive(runtime['installAllowed'] and not self._runtime_busy)
                button.connect('clicked',self._install_runtime);row.add_suffix(button)
            self.integration_group.add(row);self.integration_rows.append(row)
        except (OSError,PolicyError,ValueError) as error:
            row=self._row('MCP 环境',str(error));self.integration_group.add(row);self.integration_rows.append(row)
        for item in self.integrations.list():
            if item.get('blocked'):
                row=self._row(item['name'],item['blocked'])
            else:
                status=('已管理' if item['managed'] else '未配置')+' · '+('已检测到' if item['detected'] else '未检测到')+' · '+('MCP 解释器存在' if item['runtimeReady'] else 'MCP 环境待安装')
                if item['currentMode']:status+=' · '+item['currentMode']
                if item['host']=='dsh':status+=' · MCP 需导入 Profile'
                row=self._row(item['name'],status)
                button=Gtk.Button(label='修复 / 升级' if item['managed'] else '一键配置',valign=Gtk.Align.CENTER)
                button.connect('clicked',lambda *_,h=item['host']:self._integration_preview(h));row.add_suffix(button)
                switch=Gtk.Button(label='切换标准' if item['currentMode']=='lite' else '使用 Lite',valign=Gtk.Align.CENTER)
                switch.connect('clicked',lambda *_,h=item['host'],m='standard' if item['currentMode']=='lite' else 'lite':self._integration_preview(h,mode=m));row.add_suffix(switch)
                if item['managed']:
                    probe=Gtk.Button(label='测试连接',valign=Gtk.Align.CENTER)
                    probe.set_sensitive(item['runtimeReady'])
                    probe.connect('clicked',lambda b,h=item['host']:self._test_integration(h,b));row.add_suffix(probe)
                    remove=Gtk.Button(label='卸载',valign=Gtk.Align.CENTER)
                    remove.connect('clicked',lambda *_,h=item['host']:self._integration_preview(h,True));row.add_suffix(remove)
            self.integration_group.add(row);self.integration_rows.append(row)
            if item['host'] in ('codex','zcode') and not item.get('blocked'):
                try:
                    hs=HookInstall(self.integrations).status(item['host']);hr=self._row(item['name']+' 自动联动','已启用（可选）' if hs['enabled'] else '旧注册已暂停 · 默认仅 MCP 主动调用' if hs['managed'] else '关闭 · 仅 MCP 主动调用')
                    hb=Gtk.Button(label='卸载联动' if hs['managed'] else '启用联动',valign=Gtk.Align.CENTER)
                    hb.connect('clicked',lambda *_,h=item['host'],remove=hs['managed']:self._hook_preview(h,remove));hr.add_suffix(hb)
                    if hs['managed'] and not hs['enabled']:
                        enable=Gtk.Button(label='重新启用',valign=Gtk.Align.CENTER)
                        enable.connect('clicked',lambda *_,h=item['host']:self._hook_preview(h,False));hr.add_suffix(enable)
                    self.integration_group.add(hr);self.integration_rows.append(hr)
                except (OSError,ValueError,PolicyError):pass
    def refresh(self):
        self._refresh_integrations()
        try:data=self.monitor.snapshot()
        except (PolicyError,OSError,ValueError) as error:
            self.summary.set_subtitle('读取失败：'+str(error));return
        for group,rows in ((self.grants,self._grant_rows),(self.sessions,self._session_rows),(self.events,self._event_rows)):self._reset(group,rows)
        count=sum(x['active'] for x in data['grants'])
        self.summary.set_subtitle(f'{count} 个有效授权 · {len(data["sessions"])} 个运行中的 MCP 进程')
        for entry in data['grants']:
            scope=' / '.join(SCOPE_LABELS.get(s,s) for s in entry['scopes'])
            row=self._row(entry['profile'],(('长期有效' if entry['expiresAt']==0 else '有效至 '+date_text(entry['expiresAt'])) if entry['active'] else '已过期')+' · '+scope)
            edit=Gtk.Button(icon_name='document-edit-symbolic',valign=Gtk.Align.CENTER)
            edit.set_tooltip_text('编辑授权');edit.connect('clicked',lambda *_,e=entry:self.edit_grant(e));row.add_suffix(edit)
            revoke=Gtk.Button(label='撤销',valign=Gtk.Align.CENTER);revoke.add_css_class('destructive-action')
            revoke.connect('clicked',lambda *_,p=entry['profile']:self.revoke(p));row.add_suffix(revoke)
            self.grants.add(row);self._grant_rows.append(row)
        if not self._grant_rows:
            row=self._row('暂无授权','智能体默认不能访问');self.grants.add(row);self._grant_rows.append(row)
        for entry in data['sessions']:
            row=self._row(entry['profile'],('授权有效' if entry['authorized'] else '授权失效 · 调用将被拒绝')+' · '+date_text(entry['startedAt']))
            self.sessions.add(row);self._session_rows.append(row)
        if not self._session_rows:
            row=self._row('暂无运行中的 MCP 进程','SDK 直接调用不计入此列表')
            self.sessions.add(row);self._session_rows.append(row)
        for entry in data['events'][:40]:
            row=self._row(entry['profile']+' · '+OP_LABELS[entry['operation']],date_text(entry['at'])+' · '+STATUS_LABELS[entry['outcome']])
            self.events.add(row);self._event_rows.append(row)
        if not self._event_rows:
            row=self._row('暂无操作记录','');self.events.add(row);self._event_rows.append(row)
