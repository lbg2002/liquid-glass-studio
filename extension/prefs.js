import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';
import {addActivationPage} from './island/activationPrefs.js';
import {addNmcLocationRows} from './island/nmcLocationPrefs.js';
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
        window.set_title('Liquid Shell · 快捷设置');

        const page = new Adw.PreferencesPage({
            title: '外观与交互',
            icon_name: 'preferences-desktop-appearance-symbolic',
        });

        const launchGroup = new Adw.PreferencesGroup({
            title: '桌面管理器',
            description: '打开完整设置，按 Ctrl+F 搜索功能。',
        });

        const managerPath = resolveManagerExecutable();
        const launchRow = new Adw.ActionRow({
            title: '打开 Liquid Shell 管理器',
            subtitle: managerPath
                ? '预览外观、设置中转站与应用联动'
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
            ['touch-only', '触碰时渲染'],
            ['adaptive', '持续动态折射'],
            ['eco-css', '静态玻璃 · 省电'],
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

        const motionRow = new Adw.SwitchRow({
            title: '减弱动效',
            subtitle: '跳过灵动岛、中转站与设置切页的过渡动画',
        });
        settings.bind('reduce-motion', motionRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        quickGroup.add(motionRow);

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

        const weatherRow = new Adw.SwitchRow({
            title: '灵动岛按需天气与降雨预警',
            subtitle: '开启后可在灵动岛工具条查看当前温度与天气状态',
        });
        settings.bind('island-enable-weather', weatherRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        quickGroup.add(weatherRow);

        if (settings.settings_schema?.has_key?.('island-weather-city')) {
            const cityRow = new Adw.ActionRow({
                title: '天气城市（支持全球城市）',
                subtitle: '支持中英文城市名或经纬度（如 Tokyo、London、北京、35.68,139.77），留空为自动定位',
            });
            const cityBox = new Gtk.Box({
                orientation: Gtk.Orientation.HORIZONTAL,
                spacing: 6,
                valign: Gtk.Align.CENTER,
            });
            const cityEntry = new Gtk.Entry({
                placeholder_text: '上海 闵行 / Tokyo / NMC 城市网址',
                width_chars: 18,
                text: settings.get_string('island-weather-city') || '',
            });
            const applyCity = () => {
                settings.set_string('island-weather-city', (cityEntry.get_text() || '').trim());
            };
            cityEntry.connect('activate', applyCity);
            const cityBtn = new Gtk.Button({label: '应用'});
            cityBtn.connect('clicked', applyCity);
            cityBox.append(cityEntry);
            cityBox.append(cityBtn);
            cityRow.add_suffix(cityBox);
            quickGroup.add(cityRow);
            addNmcLocationRows(quickGroup,settings,cityEntry);
        }

        const islandOptions = [["island-idle-style","无活动待机样式",[["whale","鲸游"],["weather","彩色天气"],["signature","个性签名"],["wave","呼吸律动"],["minimal","极简"],["hidden","隐藏（原行为）"]]],["island-expand-trigger","通知展开方式",[["hover","鼠标悬浮"],["click","鼠标点击"]]],["island-animation-style","过渡动画",[["spring","弹性展开"],["fluid","胶囊舒展"],["smooth","平滑伸缩"],["fade","柔和渐变"],["none","无动画"]]],["island-weather-source","天气数据源",[["auto","自动选择"],["nmc","中央气象台"],["open-meteo","Open-Meteo"],["wttr","wttr.in"]]]];
        islandOptions.push(...[["island-weather-left","天气左侧",[["sunrise","日出"],["sunset","日落"],["wind","风向风力"],["humidity","湿度"],["feels","体感温度"],["none","隐藏"]]],["island-weather-right","天气右侧",[["sunrise","日出"],["sunset","日落"],["wind","风向风力"],["humidity","湿度"],["feels","体感温度"],["none","隐藏"]]],["island-weather-card-mode","天气悬浮卡片",[["auto","自动（小时优先）"],["current","当前实况"],["hourly","未来24小时"],["weekly","未来7天"]]]]);
        for (const [key, title, options] of islandOptions) {
            const row = new Adw.ComboRow({title, model: Gtk.StringList.new(options.map(o => o[1]))});
            const current = settings.get_string(key);
            row.selected = Math.max(0, options.findIndex(o => o[0] === (key === 'island-idle-style' && current === 'fish' ? 'whale' : current)));
            row.connect('notify::selected', () => {
                const option = options[row.selected];
                if (option)
                    settings.set_string(key, option[0]);
            });
            quickGroup.add(row);
        }
        for (const [key,title] of [['island-signature-text','个性签名'],['island-signature-color','签名颜色（#RRGGBB）']]) {
            const row = new Adw.EntryRow({title, text: settings.get_string(key)});
            row.connect('changed', () => settings.set_string(key, row.text.slice(0,120)));
            quickGroup.add(row);
        }
        for (const [key,title] of [['island-signature-bold','签名粗体'],['island-weather-compact','天气极简显示'],['island-weather-show-city','显示天气城市'],['island-weather-solar-tint','晨昏渐变玻璃']]) {
            const row = new Adw.SwitchRow({title});
            settings.bind(key,row,'active',Gio.SettingsBindFlags.DEFAULT);
            quickGroup.add(row);
        }
        for (const [key, title, min, max, step] of [
            ['island-whale-period-sec', '鲸游周期（秒）', 30, 90, 2],
            ['island-animation-duration-ms', '展开动画时长（ms）', 150, 600, 50],
            ['island-weather-interval-min', '天气刷新间隔（分钟）', 5, 120, 5],
        ]) {
            const row = new Adw.SpinRow({title, adjustment: new Gtk.Adjustment({
                lower: min, upper: max, step_increment: step, page_increment: step,
                value: settings.get_int(key),
            }), digits: 0});
            row.connect('notify::value', () => settings.set_int(key, Math.round(row.value)));
            quickGroup.add(row);
        }
        page.add(quickGroup);
        window.add(page);
        addActivationPage(window,settings);
    }
}
