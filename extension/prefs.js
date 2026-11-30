import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';
import { ExtensionPreferences } from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

function resolveManagerExecutable() {
    for (const cmd of ['liquid-shell', 'liquid-glass-studio']) {
        const localBin = GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', cmd]);
        if (GLib.file_test(localBin, GLib.FileTest.IS_EXECUTABLE))
            return localBin;
        const found = GLib.find_program_in_path(cmd);
        if (found)
            return found;
    }
    return null;
}

export default class LiquidShellPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        window.set_title('Liquid Shell · 扩展快捷设置');

        const page = new Adw.PreferencesPage({
            title: 'Liquid Shell 引擎',
            icon_name: 'preferences-desktop-appearance-symbolic',
        });

        const launchGroup = new Adw.PreferencesGroup({
            title: '桌面管理器',
            description: '使用独立工作台可实时预览液态玻璃与灵动岛、精细调节光学参数与省电策略',
        });

        const managerPath = resolveManagerExecutable();
        const launchRow = new Adw.ActionRow({
            title: '打开 Liquid Shell 管理器',
            subtitle: managerPath
                ? '包含实时交互桌面预览画布、灵动岛排版、预设切换与电池策略'
                : '未检测到本地桌面管理器（若通过扩展商店安装，可在下方直接切换开关，或克隆仓库运行 ./install.sh 获取完整工作台）',
        });
        const launchBtn = new Gtk.Button({
            label: managerPath ? '启动管理器' : '未安装工作台',
            valign: Gtk.Align.CENTER,
            css_classes: managerPath ? ['suggested-action', 'pill'] : ['pill'],
            sensitive: Boolean(managerPath),
        });
        launchBtn.connect('clicked', () => {
            if (!managerPath)
                return;
            try {
                Gio.Subprocess.new([managerPath], Gio.SubprocessFlags.NONE);
            } catch (_e) {
                launchRow.set_subtitle('启动桌面管理器失败，请检查 ~/.local/bin/liquid-glass-studio');
            }
        });
        launchRow.add_suffix(launchBtn);
        if (managerPath)
            launchRow.set_activatable_widget(launchBtn);
        launchGroup.add(launchRow);
        page.add(launchGroup);

        const quickGroup = new Adw.PreferencesGroup({
            title: '快捷开关',
        });

        const enabledRow = new Adw.SwitchRow({
            title: '启用液态玻璃引擎',
            subtitle: '关闭后立即卸载交互着色器并还原默认外观',
        });
        settings.bind('enabled', enabledRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        quickGroup.add(enabledRow);

        const modes = [
            ['touch-only', '触碰即渲 · 闲置零渲染 (推荐)'],
            ['adaptive', '智能动态折射 · 全时开启'],
            ['eco-css', '纯 CSS 省电模式 · 零 GPU 着色器'],
        ];
        const model = Gtk.StringList.new(modes.map(m => m[1]));
        const modeRow = new Adw.ComboRow({
            title: '渲染策略',
            subtitle: '触碰即渲仅在鼠标悬停或点击时激活 GLSL 高光与透镜',
            model,
        });
        const current = settings.get_string('render-mode');
        const idx = Math.max(0, modes.findIndex(m => m[0] === current));
        modeRow.set_selected(idx);
        modeRow.connect('notify::selected', () => {
            const chosen = modes[modeRow.get_selected()];
            if (chosen)
                settings.set_string('render-mode', chosen[0]);
        });
        quickGroup.add(modeRow);

        const topBarRow = new Adw.SwitchRow({
            title: '顶栏静态玻璃 + 触碰流光',
            subtitle: '平时静态玻璃零重绘，鼠标悬停顶栏按钮时激活液态胶囊',
        });
        settings.bind('apply-top-bar', topBarRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        quickGroup.add(topBarRow);

        const panelMenusRow = new Adw.SwitchRow({
            title: '顶栏全部弹窗实时下层折射',
            subtitle: '适配应用、位置、日历通知、快捷设置与第三方托盘弹窗',
        });
        settings.bind('apply-panel-menus', panelMenusRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        quickGroup.add(panelMenusRow);

        const islandRow = new Adw.SwitchRow({
            title: '启用灵动岛（iOS 居中胶囊）',
            subtitle: '顶栏实时显示播放中的音乐、歌词与开放应用活动（平时 0 轮询）',
        });
        settings.bind('island-enabled', islandRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        quickGroup.add(islandRow);

        const cardStyles = [
            ['liquid-glass', '原生液态玻璃折射（默认 · 独立内置）'],
            ['frosted-css', '半透明磨砂 CSS 底色（超低功耗）'],
        ];
        const cardStyleModel = Gtk.StringList.new(cardStyles.map(m => m[1]));
        const cardStyleRow = new Adw.ComboRow({
            title: '通知与卡片背景样式',
            subtitle: '由灵动岛独立渲染背景折射，不依赖其他第三方扩展',
            model: cardStyleModel,
        });
        const curCardStyle = settings.get_string('island-card-style');
        const cardStyleIdx = Math.max(0, cardStyles.findIndex(m => m[0] === curCardStyle));
        cardStyleRow.set_selected(cardStyleIdx);
        cardStyleRow.connect('notify::selected', () => {
            const chosen = cardStyles[cardStyleRow.get_selected()];
            if (chosen)
                settings.set_string('island-card-style', chosen[0]);
        });
        quickGroup.add(cardStyleRow);

        page.add(quickGroup);
        window.add(page);
    }
}
