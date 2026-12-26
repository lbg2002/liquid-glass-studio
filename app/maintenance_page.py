"""Single-confirmation software update surface for Liquid Shell."""
import json
from pathlib import Path
import threading

from gi.repository import Adw, GLib, Gtk, Pango
from liquid_island.maintenance import Maintenance
from liquid_island import software_update as updates


class MaintenancePage(Gtk.Box):
    def __init__(self, toast):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.manager = Maintenance()
        self.busy = False
        self.offer = None
        self.dialog = None
        self.process = None

        clamp = Adw.Clamp(maximum_size=580, tightening_threshold=420)
        self.append(clamp)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        clamp.set_child(content)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=16)
        icon = Path(__file__).resolve().parents[1]/'assets/io.github.lbg2002.LiquidGlassStudio.svg'
        hero.append(Gtk.Image(file=str(icon), pixel_size=96, margin_bottom=6))
        hero.append(Gtk.Label(label='Liquid Shell', css_classes=['title-1']))
        try:
            current = '版本 ' + self.manager.current_version()
        except Exception:
            current = '无法读取版本'
        hero.append(Gtk.Label(label=current, css_classes=['dim-label', 'numeric']))
        content.append(hero)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, css_classes=['lgs-update-card'])
        content.append(card)
        line = Gtk.Box(spacing=14)
        card.append(line)
        self.symbol = Gtk.Image(icon_name='software-update-available-symbolic', pixel_size=23,
                                css_classes=['lgs-update-icon'])
        self.symbol.set_valign(Gtk.Align.CENTER)
        line.append(self.symbol)
        self.spinner = Gtk.Spinner(visible=False, width_request=40)
        line.append(self.spinner)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                       hexpand=True, valign=Gtk.Align.CENTER)
        self.title = Gtk.Label(xalign=0, wrap=True, css_classes=['heading'])
        self.detail = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                css_classes=['dim-label', 'caption'])
        info.append(self.title)
        info.append(self.detail)
        line.append(info)
        self.progress = Gtk.ProgressBar(visible=False)
        card.append(self.progress)
        self.button = Gtk.Button(label='检查更新', halign=Gtk.Align.END,
                                 css_classes=['pill', 'suggested-action', 'lgs-update-action'])
        self.button.connect('clicked', self._clicked)
        self.button.set_valign(Gtk.Align.CENTER)
        line.append(self.button)
        self._show('软件更新', '获取最新正式版和更新内容。')
        try:
            result = self.manager.last_result()
            if result and not result.get('pending') and result.get('tag'):
                if result.get('ok'):
                    self._show('已完成更新', '已安装 ' + result['tag'], icon='emblem-ok-symbolic')
                else:
                    self._error(result['message'])
        except (OSError, ValueError, RuntimeError, KeyError):
            pass

    def _show(self, title, detail, action='检查更新', icon='software-update-available-symbolic'):
        self.busy = action is None
        self.title.set_text(title)
        self.detail.set_text(detail)
        self.symbol.set_from_icon_name(icon)
        self.symbol.set_visible(not self.busy)
        self.spinner.set_visible(self.busy)
        self.spinner.set_spinning(self.busy)
        self.button.set_visible(not self.busy)
        self.button.set_sensitive(not self.busy)
        if action:
            self.button.set_label(action)
        self.progress.set_visible(False)

    def _error(self, message):
        self.offer = None
        self._show('更新未完成', message, '重试', 'dialog-warning-symbolic')

    def _clicked(self, *_):
        if self.busy or self.dialog:
            return
        if self.offer:
            self._confirm()
            return
        self._show('正在检查更新…', '正在获取正式版本信息', None)

        def check():
            try:
                GLib.idle_add(self._checked, updates.check(self.manager), None)
            except Exception as exc:
                GLib.idle_add(self._checked, None, updates.message(exc))
        threading.Thread(target=check, daemon=True).start()

    def _checked(self, offer, error):
        if error:
            self._error(error)
        elif not offer:
            now = GLib.DateTime.new_now_local().format('%H:%M')
            self._show('已是最新版本', '上次检查  ' + now, '重新检查', 'emblem-ok-symbolic')
        else:
            self.offer = offer
            size = GLib.format_size(offer['size'])
            self._show('发现新版本 ' + offer['tag'], '正式版  ·  ' + size, '查看更新')
            if self.get_mapped():
                self._confirm()
        return False

    def _confirm(self):
        offer = self.offer
        dialog = self.dialog = Adw.AlertDialog(
            heading='更新至 ' + offer['tag'].removeprefix('v'),
            body='Liquid Shell  ·  ' + GLib.format_size(offer['size']))
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                    propagate_natural_height=True, max_content_height=220)
        notes = Gtk.Label(label=offer['notes'], xalign=0, selectable=False, wrap=True,
                          max_width_chars=38, wrap_mode=Pango.WrapMode.WORD_CHAR,
                          css_classes=['lgs-update-notes'])
        scroll.set_child(notes)
        content.append(scroll)
        content.append(Gtk.Label(label='确认后将在后台下载。安装时设置窗口会关闭，完成后会通知你。',
                                 xalign=0, wrap=True, max_width_chars=38,
                                 css_classes=['dim-label', 'caption']))
        dialog.set_extra_child(content)
        dialog.add_response('cancel', '稍后')
        dialog.add_response('install', '立即更新')
        dialog.set_response_appearance('install', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response('cancel')

        def respond(_, choice):
            if self.dialog is not dialog:
                return
            self.dialog = None
            if choice == 'install' and not self.busy:
                self._start(offer)
            elif choice != 'install':
                # Always refresh on the next check, including after a newer release.
                self.offer = None
                self.button.set_label('检查更新')
        dialog.connect('response', respond)
        dialog.present(self.get_root())

    def _start(self, offer):
        self._show('正在下载 ' + offer['tag'], '可以继续使用其他应用。', None)

        def watch():
            try:
                child = updates.launch(self.manager, offer)
                self.process = child
                for line in child.stdout:
                    event, data = json.loads(line)
                    GLib.idle_add(self._event, event, data)
                    if event in ('ready', 'error', 'done'):
                        return
                GLib.idle_add(self._error, '后台更新已停止，请重试。')
            except Exception as exc:
                GLib.idle_add(self._error, updates.message(exc))
        threading.Thread(target=watch, daemon=True).start()

    def _event(self, event, data):
        if event == 'download':
            self.progress.set_fraction(data)
            self.progress.set_visible(True)
            self.detail.set_text(f'已下载 {int(data * 100)}%')
        elif event == 'verify':
            self._show('正在校验更新…', '正在核对安装包和版本。', None)
        elif event == 'ready':
            self._show('正在安装…', '安装完成后会通知你。', None)
            # Retain the helper's stdin until the GTK process exits and releases its lease.
            root = self.get_root()
            if root and root.get_application():
                root.get_application().quit()
        elif event == 'error':
            self._error(data)
        return False
