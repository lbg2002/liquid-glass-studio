import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {formatMs, idleWeatherColor} from './islandLogic.js';
import {daylightPercent,trendBars,rideWindow,forecastMode,weatherIcon,solarPhase,solarPalette,weatherDisplayCondition,weatherTrend,futureWeatherSlots} from './weatherModel.js';

const TOOL_SPECS = [
    {id: 'pomodoro', icon: 'alarm-symbolic', tip: '番茄专注', check: c => c.islandEnableQuickTools !== false},
    {id: 'calc', icon: 'accessories-calculator-symbolic', tip: '极速计算/换算', check: c => c.islandEnableQuickTools !== false},
    {id: 'pinplan', icon: 'view-list-symbolic', tip: 'PinPlan 轻笺', check: c => c.islandEnableQuickTools !== false && c.islandPinplan && !c.islandPrivateNotifications},
    {id: 'scratch', icon: 'document-edit-symbolic', tip: '本地草稿', check: c => c.islandEnableQuickTools !== false && !c.islandPinplan},
    {id: 'picker', icon: 'color-select-symbolic', tip: '屏幕取色', check: c => c.islandEnableQuickTools !== false, instant: 'pickColor'},
    {id: 'caffeine', icon: 'display-brightness-symbolic', tip: '防息屏', check: c => c.islandEnableQuickTools !== false, instant: 'toggleCaffeine'},
    {id: 'nightlight', icon: 'night-light-symbolic', tip: '夜间护眼色温', check: c => c.islandEnableQuickTools !== false, instant: 'toggleNightLight'},
    {id: 'devices', icon: 'battery-good-symbolic', tip: '设备与连接', check: c => !c.islandPrivateNotifications && (c.islandEnableBluetooth || c.islandEnablePowerEvents || c.islandEnableNetwork)},
    {id: 'mixer', icon: 'audio-speakers-symbolic', tip: '混音与电源', check: c => c.islandEnableAudioMixer !== false || c.islandEnablePowerEvents !== false},
    {id: 'weather', icon: 'weather-few-clouds-symbolic', tip: '实时天气', check: c => Boolean(c.islandEnableWeather)||c.islandIdleStyle==='weather'},
    {id: 'tasks', icon: 'system-run-symbolic', tip: '智能体任务', check: c => Boolean(c.islandEnableDbusApi)},
    {id: 'history', icon: 'document-open-recent-symbolic', tip: '最近已关闭通知', check: c => !c.islandPrivateNotifications && c.islandNotifHistory !== false},
];

export class IslandToolsPanel {
    constructor(handlers = {}, {onCollapseRequest, onLayoutChanged} = {}) {
        this._handlers = handlers;
        this._onCollapseRequest = onCollapseRequest;
        this._onLayoutChanged = onLayoutChanged;
        this._config = {};
        this._activeTool = null;
        this._renderedTool = null;
        this._reader = null;
        this._focusIdleId = 0;
        this._calcExpr = '';
        this._scratchDraft = null;
        this._pinnedWins = new Set();
        this._weatherView = 'trend';
        this._toolButtons = new Map();

        this._strip = new St.BoxLayout({
            style_class: 'ls-island-tools-strip',
            x_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        this._panel = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-tool-panel',
            visible: false,
            x_expand: true,
        });
    }

    get stripActor() {
        return this._strip;
    }

    get panelActor() {
        return this._panel;
    }

    get activeTool() {
        return this._activeTool;
    }

    stopTimers() {
        if(this._reader) {
            this._reader.force_exit();
            this._reader=null;
        }
        if (this._focusIdleId) {
            GLib.source_remove(this._focusIdleId);
            this._focusIdleId = 0;
        }
    }

    closeTool() {
        if (this._scratchDirty)
            this._commitDraft();
        this._activeTool = null;
        this._renderedTool = null;
        if (!this._scratchDirty) this._scratchDraft = null;
        this.stopTimers();
        this._panel.destroy_all_children();
        this._panel.visible = false;
    }

    showWeather(config) {
        this._config=config||{};
        this._activeTool='weather';
        this._weatherMode=null;
        this.refresh();
    }

    openTool(toolId) {
        if (!toolId || (toolId==='pinplan' && (!this._config?.islandPinplan || this._config.islandPrivateNotifications)))
            return;
        if (this._activeTool === toolId && this._panel.visible) {
            this.closeTool();
            this._onLayoutChanged?.();
            return;
        }
        this._activeTool = toolId;
        if(toolId==='weather')this._weatherMode=null;
        this.refresh();
        this._onLayoutChanged?.();
    }

    setInteractive(enabled) {
        for (const btn of this._toolButtons.values())
            btn.reactive = enabled;
        this._panel.reactive = enabled;
        for (const child of this._panel.get_children()) {
            if ('reactive' in child)
                child.reactive = enabled;
        }
    }

    sync(config, mode) {
        this._config = config || {};
        if (mode !== 'expanded') {
            this.stopTimers();
            this._strip.visible = false;
            this._panel.visible = false;
            return;
        }

        const state = this._handlers.getToolState?.() || {};
        const visibleSpecs = TOOL_SPECS.filter(spec => spec.check(this._config));
        const stripKey = JSON.stringify([visibleSpecs.map(s=>s.id), this._activeTool,
            state.caffeineActive, state.nightLight]);
        const rebuild = this._stripKey !== stripKey;
        if (rebuild) {
            this._stripKey = stripKey;
            this._strip.destroy_all_children();
            this._toolButtons.clear();
        }

        if (visibleSpecs.length === 0) {
            this._strip.visible = false;
            this.closeTool();
            return;
        }

        for (const spec of rebuild ? visibleSpecs : []) {
            const active = this._activeTool === spec.id ||
                (spec.id === 'caffeine' && state.caffeineActive) ||
                (spec.id === 'nightlight' && state.nightLight);
            const btn = new St.Button({
                style_class: active
                    ? 'ls-island-tool-icon-btn ls-island-tool-icon-btn-active'
                    : 'ls-island-tool-icon-btn',
                accessible_name: spec.tip, child: new St.Icon({icon_name: spec.icon, icon_size: 14}),
                reactive: true,
                can_focus: true,
            });
            btn.connect('clicked', () => {
                if (spec.instant === 'pickColor') {
                    this._handlers.pickColor?.();
                    return;
                }
                if (spec.instant === 'toggleCaffeine') {
                    this._handlers.toggleCaffeine?.();
                    this.sync(this._config, 'expanded');
                    return;
                }
                if (spec.instant === 'toggleNightLight') {
                    this._handlers.toggleNightLight?.();
                    this.sync(this._config, 'expanded');
                    return;
                }
                this.openTool(spec.id);
                this.sync(this._config, 'expanded');
            });
            this._toolButtons.set(spec.id, btn);
            this._strip.add_child(btn);
        }
        this._strip.visible = true;

        if (this._activeTool && visibleSpecs.some(s => s.id === this._activeTool)) {
            const detailKey = JSON.stringify(this._activeTool === 'weather'
                ? [state.weather, this._config.islandWeatherCardMode, this._weatherMode]
                : this._activeTool === 'devices' ? [this._handlers.getDevices?.(), this._handlers.getPowerState?.(),state.network,
                    config.islandEnableNetwork,config.islandEnableBluetooth,config.islandEnablePowerEvents]
                : this._activeTool === 'tasks' ? state.tasks : null);
            const unchanged = this._detailKey === detailKey;
            this._detailKey = detailKey;
            const keepMounted = this._panel.visible &&
                this._renderedTool === this._activeTool &&
                (this._activeTool === 'scratch' || this._activeTool === 'calc' ||
                    this._activeTool === 'pinplan' || (unchanged && ['weather','tasks','devices'].includes(this._activeTool))) &&
                this._panel.get_n_children() > 0;
            if (!keepMounted)
                this.refresh();
        } else {
            this.closeTool();
        }
    }

    refresh() {
        this.stopTimers();
        if (!this._activeTool) {
            this._renderedTool = null;
            this._panel.visible = false;
            return;
        }
        this._renderedTool = this._activeTool;
        this._restoreWeatherViewFocus=this._activeTool==='weather'?global.stage.get_key_focus()?._weatherViewId:null;
        this._panel.destroy_all_children();
        if(this._activeTool!=='weather')this._panel.remove_style_class_name('ls-weather-short');
        this._panel.visible = true;

        if (this._activeTool === 'pomodoro')
            this._renderPomodoro();
        else if (this._activeTool === 'calc')
            this._renderCalc();
        else if (this._activeTool === 'scratch')
            this._renderScratch();
        else if (this._activeTool === 'devices')
            this._renderDevices();
        else if (this._activeTool === 'mixer')
            this._renderMixerAndPower();
        else if (this._activeTool === 'weather')
            this._renderWeather();
        else if (this._activeTool === 'pinplan')
            this._renderPinPlan();
        else if (this._activeTool === 'tasks')
            this._renderTasks();
        else if (this._activeTool === 'history')
            this._renderHistory();
        else
            this.closeTool();
    }

    _addHeader(title, rightWidget = null) {
        const row = new St.BoxLayout({style_class: 'ls-island-tool-header', y_align: Clutter.ActorAlign.CENTER});
        const lbl = new St.Label({text: title, style_class: 'ls-island-tool-title', x_expand: true});
        row.add_child(lbl);
        if (rightWidget)
            row.add_child(rightWidget);
        const closeBtn = new St.Button({
            style_class: 'ls-island-mini-close',
            child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 12}),
            reactive: true,
        });
        closeBtn.connect('clicked', () => {
            this.closeTool();
            this._onLayoutChanged?.();
        });
        row.add_child(closeBtn);
        this._panel.add_child(row);
    }

    _makePill(label, active, handler) {
        const btn = new St.Button({
            label,
            style_class: active ? 'ls-island-tool-pill ls-island-tool-pill-active' : 'ls-island-tool-pill',
            reactive: true,
            can_focus: true,
        });
        btn.connect('clicked', handler);
        return btn;
    }

    _renderPomodoro() {
        const state = this._handlers.getToolState?.()?.pomodoro;
        const status = state
            ? `剩余 ${formatMs(Math.max(0, state.endMs - Date.now()))}`
            : '空闲 · 一键开始专注';
        this._addHeader('番茄专注', new St.Label({text: status, style_class: 'ls-island-tool-sub'}));
        const row = new St.BoxLayout({style_class: 'ls-island-tool-row'});
        if(!state)row.add_child(this._makePill('休息 5 分钟',false,()=>{
            this._handlers.startPomodoro?.(5,true);
            this.refresh();
        }));
        for (const mins of [15, 25, 45]) {
            row.add_child(this._makePill(`${mins} 分钟`, false, () => {
                this._handlers.startPomodoro?.(mins);
                this.refresh();
            }));
        }
        if (state) {
            row.add_child(this._makePill('停止', true, () => {
                this._handlers.cancelPomodoro?.();
                this.refresh();
            }));
        }
        this._panel.add_child(row);
    }

    _renderCalc() {
        this._addHeader('极速计算 / 单位换算');
        const entry = new St.Entry({
            style_class: 'ls-island-tool-entry',
            hint_text: '如 (1920*1080)/2 或 64GB to MB 或 Unix 时间戳',
            text: this._calcExpr,
            can_focus: true,
            x_expand: true,
        });
        const resRow = new St.BoxLayout({style_class: 'ls-island-tool-row', y_align: Clutter.ActorAlign.CENTER});
        const resLbl = new St.Label({text: '输入表达式实时计算（回车复制）', style_class: 'ls-island-tool-sub', x_expand: true});
        resLbl.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        let lastResult = '';
        const copyBtn = this._makePill('复制', false, () => {
            if (lastResult)
                this._handlers.copyText?.(lastResult);
        });
        copyBtn.visible = false;
        resRow.add_child(resLbl);
        resRow.add_child(copyBtn);

        const evaluate = () => {
            this._calcExpr = entry.get_text();
            const out = this._handlers.evalCalc?.(this._calcExpr);
            if (out?.ok) {
                lastResult = out.result;
                resLbl.set_text(`= ${out.result}`);
                copyBtn.visible = true;
            } else {
                lastResult = '';
                resLbl.set_text(this._calcExpr.trim() ? '等待有效表达式…' : '输入表达式实时计算（回车复制）');
                copyBtn.visible = false;
            }
        };
        entry.clutter_text.connect('text-changed', evaluate);
        entry.clutter_text.connect('activate', () => {
            evaluate();
            if (lastResult) {
                this._handlers.copyText?.(lastResult);
                resLbl.set_text(`已复制: ${lastResult}`);
            }
        });
        this._panel.add_child(entry);
        this._panel.add_child(resRow);
        this._focusIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._focusIdleId = 0;
            if (this._activeTool === 'calc' && this._panel.visible)
                entry.grab_key_focus?.();
            return GLib.SOURCE_REMOVE;
        });
        if (this._calcExpr)
            evaluate();
    }

    _commitDraft() {
        this._scratchDirty = !this._handlers.saveScratchpad?.(this._scratchDraft);
        return !this._scratchDirty;
    }

    _renderScratch() {
        if (this._scratchDraft === null)
            this._scratchDraft = this._handlers.readScratchpad?.() ?? null;
        if (this._scratchDraft === null) {
            this._panel.add_child(this._makePill('读取失败，点击重试', false, () => this.refresh()));
            return;
        }
        const hint = new St.Label({text: this._scratchDirty ? '未保存，请重试' : '自动保存至本地笔记', style_class: 'ls-island-tool-sub'});
        this._addHeader('轻量悬浮便签', hint);
        const entry = new St.Entry({
            style_class: 'ls-island-tool-entry',
            hint_text: '随手记一段文字 / 待办，回车保存…',
            text: this._scratchDraft,
            can_focus: true,
            x_expand: true,
        });
        entry.clutter_text.connect('text-changed', () => {
            this._scratchDraft = entry.get_text();
            this._scratchDirty = true;
        });
        const row = new St.BoxLayout({style_class: 'ls-island-tool-row'});
        row.add_child(this._makePill('保存', false, () => {
            this._scratchDraft = entry.get_text();
            this._scratchDirty = true;
            hint.set_text(this._commitDraft() ? '已保存' : '保存失败，请重试');
        }));
        row.add_child(this._makePill('清空', false, () => {
            if (!this._handlers.saveScratchpad?.('')) {
                hint.set_text('清空失败');
                return;
            }
            entry.set_text('');
            this._scratchDraft = '';
            this._scratchDirty = false;
            hint.set_text('已清空');
        }));
        entry.clutter_text.connect('activate', () => {
            this._scratchDraft = entry.get_text();
            this._scratchDirty = true;
            hint.set_text(this._commitDraft() ? '已保存' : '保存失败，请重试');
        });
        this._panel.add_child(entry);
        this._panel.add_child(row);
    }

    _renderDevices() {
        this._addHeader('设备与连接');
        const line=text=>{
            const label=new St.Label({text,style_class:'ls-island-tool-sub',x_expand:true});
            label.clutter_text.ellipsize=Pango.EllipsizeMode.END;
            this._panel.add_child(label);
        };
        if(this._config.islandEnablePowerEvents) {
            const p=this._handlers.getPowerState?.()||{};
            const t=p.onBattery?p.timeToEmptySec:p.timeToFullSec;
            if(Number.isFinite(p.percentage))line('本机   '+Math.round(p.percentage)+'%   '+
                (p.onBattery?'电池供电':'外接电源')+(t>0?' · 约 '+Math.ceil(t/60)+(p.onBattery?' 分钟可用':' 分钟充满'):''));
        }
        if(this._config.islandEnableNetwork) {
            const n=this._handlers.getToolState?.()?.network;
            if(n)line('网络   '+(n.online?'已连接':'未连接')+(n.vpnActive?' · VPN':'')+(n.metered?' · 按流量计费':''));
        }
        if(this._config.islandEnableBluetooth) {
            const devices=this._handlers.getDevices?.()||[];
            if(!devices.length)line('暂无已连接的蓝牙设备');
            for(const d of devices)line(d.name+'   '+(d.battery>=0?d.battery+'%':'已连接'));
        }
    }

    _renderMixerAndPower() {
        const audio = this._handlers.getAudioState?.() || {};
        const power = this._handlers.getPowerState?.() || {};
        const powerSub = power.percentage != null
            ? `${Math.round(power.percentage)}%${power.energyRateW ? ` · ${power.energyRateW.toFixed(1)}W` : ''}`
            : '';
        this._addHeader('音频输出 & 电源档位', powerSub ? new St.Label({text: powerSub, style_class: 'ls-island-tool-sub'}) : null);

        if (power.profile) {
            const pRow = new St.BoxLayout({style_class: 'ls-island-tool-row'});
            for (const [id, label] of [['power-saver', '省电'], ['balanced', '平衡'], ['performance', '性能']]) {
                pRow.add_child(this._makePill(label, power.profile === id, async () => {
                    await this._handlers.setPowerProfile?.(id);
                    if (this._activeTool === 'mixer' && this._panel.visible)
                        this.refresh();
                }));
            }
            if (power.chargeLimitSupported) {
                pRow.add_child(this._makePill(
                    power.chargeLimitEnabled ? '80% 护电已开' : '80% 护电',
                    power.chargeLimitEnabled,
                    async () => {
                        await this._handlers.setChargeLimit80?.(!power.chargeLimitEnabled);
                        if (this._activeTool === 'mixer' && this._panel.visible)
                            this.refresh();
                    },
                ));
            }
            this._panel.add_child(pRow);
        }

        const sinks = audio.sinks || [];
        if (sinks.length > 0) {
            const sRow = new St.BoxLayout({style_class: 'ls-island-tool-row'});
            for (const sink of sinks.slice(0, 3)) {
                const shortName = (sink.description || sink.name || '音频').slice(0, 14);
                sRow.add_child(this._makePill(shortName, Boolean(sink.isDefault), () => {
                    this._handlers.setOutputSink?.(sink.id);
                    this.refresh();
                }));
            }
            this._panel.add_child(sRow);
        }

        const streams = (audio.streams || []).slice(0, 3);
        if (streams.length === 0) {
            this._panel.add_child(new St.Label({text: '当前无活动应用音轨', style_class: 'ls-island-tool-sub'}));
            return;
        }
        for (const st of streams) {
            const row = new St.BoxLayout({style_class: 'ls-island-tool-row', y_align: Clutter.ActorAlign.CENTER});
            const nameLbl = new St.Label({text: st.appName || st.name || '应用', style_class: 'ls-island-tool-sub', x_expand: true});
            nameLbl.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            const pctLbl = new St.Label({text: st.muted ? '静音' : `${Math.round(st.volumeFrac * 100)}%`, style_class: 'ls-island-tool-sub'});
            const minus = this._makePill('-', false, () => {
                this._handlers.setStreamVolume?.(st.id, Math.max(0, st.volumeFrac - 0.1));
                this.refresh();
            });
            const plus = this._makePill('+', false, () => {
                this._handlers.setStreamVolume?.(st.id, Math.min(1, st.volumeFrac + 0.1));
                this.refresh();
            });
            const mute = this._makePill(st.muted ? '取消静音' : '静音', Boolean(st.muted), () => {
                this._handlers.toggleStreamMute?.(st.id);
                this.refresh();
            });
            row.add_child(nameLbl);
            row.add_child(pctLbl);
            row.add_child(minus);
            row.add_child(plus);
            row.add_child(mute);
            this._panel.add_child(row);
        }
    }

    _renderPinPlan() {
        const open=this._makePill('打开轻笺', false, ()=>{
            const app=Gio.DesktopAppInfo.new('com.github.paperhead.BetterNotes.desktop');
            try {
                if(app) app.launch([], global.create_app_launch_context(0,-1));
                else Gio.Subprocess.new(['betternotes'],Gio.SubprocessFlags.NONE);
            } catch (_) { status.text='未找到 PinPlan Notes'; }
        });
        this._addHeader('PinPlan · 最近便签', open);
        const status=new St.Label({text:'读取中…',style_class:'ls-island-tool-sub'});
        this._panel.add_child(status);
        this._panel.add_child(this._makePill('刷新',false,()=>this.refresh()));
        const script=Gio.File.new_for_uri(import.meta.url).get_parent().get_child('pinplan.py').get_path();
        const path=GLib.build_filenamev([GLib.get_user_data_dir(),'betternotes','notes.db']);
        const unavailable='无法读取轻笺，请先打开 PinPlan Notes';
        try {
            const proc=Gio.Subprocess.new(['/usr/bin/python3','-IB',script,path],
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE);
            this._reader=proc;
            proc.communicate_utf8_async(null,null,(source,res)=>{
                if(this._reader!==source)return;
                this._reader=null;
                try {
                    const [,raw]=source.communicate_utf8_finish(res);
                    const notes=JSON.parse(raw);
                    status.text=notes.length?'只读预览 · 在轻笺中编辑':'暂无便签';
                    for(const [title,body] of notes) {
                        const line=new St.Label({text:title+'   '+body,style_class:'ls-island-tool-sub',x_expand:true});
                        line.clutter_text.ellipsize=Pango.EllipsizeMode.END;
                        this._panel.add_child(line);
                    }
                    this._onLayoutChanged?.();
                } catch (_) {status.text=unavailable;}
            });
        } catch (_) {status.text=unavailable;}
    }

    _renderTasks() {
        const tasks = this._handlers.getToolState?.()?.tasks || [];
        this._addHeader('智能体任务 · ' + tasks.length, new St.Label({text:'本地'}));
        const lines = tasks.slice().sort((a,b)=>Number(b.waiting)-Number(a.waiting))
            .slice(0,5).map(t => {
                const status = t.waiting ? '等待操作' : Number.isFinite(t.progress)
                    ? Math.round(t.progress*100)+'%' : '活动中';
                return [t.profile || 'Agent', status, t.title].join(' · ');
            });
        if (!lines.length) lines.push('暂无主动提交的任务');
        if (tasks.length > 5) lines.push('另有 '+(tasks.length-5)+' 项，详见活动列表');
        for (const text of lines) {
            const label = new St.Label({text,style_class:'ls-island-tool-sub'});
            label.clutter_text.ellipsize=Pango.EllipsizeMode.END;
            this._panel.add_child(label);
        }
    }


    _weatherLayout() {
        const monitor=Main.layoutManager.currentMonitor??Main.layoutManager.primaryMonitor;
        const scale=St.ThemeContext.get_for_stage(global.stage).scale_factor||1;
        const area=monitor?(Main.layoutManager.getWorkAreaForMonitor?.(monitor.index)||monitor):null;
        const width=Math.min(Number(this._config.islandCardWidth)||640,(area?.width||640)/scale-60);
        const height=(area?.height||720)/scale;
        return {compact:width<500, short:height<460, chartHeight:Math.max(100,Math.min(190,Math.round(height*.31)))*scale};
    }

    _addWeatherHero(w, mode, layout, fmt, icon) {
        const current=mode==='current';
        const main=new St.BoxLayout({style_class:'ls-island-weather-main',x_expand:true,
            x_align:current&&layout.compact?Clutter.ActorAlign.CENTER:Clutter.ActorAlign.FILL,
            y_align:Clutter.ActorAlign.CENTER});
        main.add_child(icon(w.iconName==='weather-severe-alert-symbolic'?'weather-few-clouds-symbolic':
            w.iconName||'weather-few-clouds-symbolic',current?(layout.compact?38:48):28));
        const inline=!current&&layout.short;
        const copy=new St.BoxLayout({orientation:inline?Clutter.Orientation.HORIZONTAL:Clutter.Orientation.VERTICAL,y_align:Clutter.ActorAlign.CENTER});
        copy.add_child(new St.Label({text:fmt(w.temperatureC,'°C'),
            style_class:current?(layout.compact?'ls-weather-current-temp compact':'ls-weather-current-temp'):'ls-island-weather-temp'}));
        if(inline)copy.add_child(new St.Label({text:'  '+weatherDisplayCondition(w),style_class:'ls-weather-condition',y_align:Clutter.ActorAlign.CENTER}));
        else copy.add_child(new St.Label({text:weatherDisplayCondition(w),style_class:'ls-weather-condition'}));
        main.add_child(copy);
        const hero=new St.BoxLayout({style_class:current?'ls-weather-current-box':'ls-weather-overview',
            orientation:current&&layout.compact?Clutter.Orientation.VERTICAL:Clutter.Orientation.HORIZONTAL,x_expand:true});
        hero.add_child(main);
        if(current){
            const items=[
                ['体感',fmt(w.feelsLikeC,'°C')],['湿度',fmt(w.humidity,'%')],
                ['降水量',fmt(w.observedRainMm,' mm')],['风速',fmt(w.windSpeed,w.windSpeedUnit==='m/s'?' m/s':' km/h')],
            ];
            if(Number.isFinite(w.pressureHpa))items.push(['气压',fmt(w.pressureHpa,' hPa')]);
            if(Number.isFinite(w.aqi))items.push(['AQI',fmt(w.aqi)+' '+(w.airQuality||'')]);
            const metrics=new St.BoxLayout({style_class:'ls-weather-metrics',x_expand:true});
            for(let column=0;column<2;column++){
                const group=new St.BoxLayout({style_class:'ls-weather-metric-group',x_expand:true,orientation:Clutter.Orientation.VERTICAL});
                for(let i=column;i<items.length;i+=2){
                    const [name,value]=items[i];
                    const tile=new St.BoxLayout({style_class:'ls-weather-metric',x_expand:true});
                    tile.add_child(new St.Label({text:name,style_class:'ls-weather-metric-label',x_expand:true}));
                    tile.add_child(new St.Label({text:value,style_class:'ls-weather-metric-value'}));
                    group.add_child(tile);
                }
                metrics.add_child(group);
            }
            hero.add_child(metrics);
        }else{
            hero.add_child(new St.Label({text:'体感 '+fmt(w.feelsLikeC,'°')+'  湿度 '+fmt(w.humidity,'%'),style_class:'ls-weather-condition',
                y_align:Clutter.ActorAlign.CENTER}));
        }
        this._panel.add_child(hero);
    }


    _addForecastChart(w, layout) {
        const trend=weatherTrend(w);
        if(!trend){
            this._panel.add_child(new St.Label({text:'本站暂无可绘制的气温或降水数据',
                style_class:'ls-island-tool-sub',x_align:Clutter.ActorAlign.CENTER}));
            return;
        }
        const {temperature,rain,from,to}=trend;
        const legend=new St.BoxLayout({style_class:'ls-weather-chart-legend',x_expand:true});
        legend.add_child(new St.Label({text:'━ 气温 °C'+(temperature?'':' · 未报'),style_class:'ls-weather-axis-temp'}));
        legend.add_child(new St.Label({text:'当地时间'+(temperature?.missing||rain?.missing?' · 缺测留空':''),
            style_class:'ls-weather-chart-time',x_expand:true,x_align:Clutter.ActorAlign.CENTER}));
        legend.add_child(new St.Label({text:'▮ 降水 mm'+(!rain?' · 未报':rain.hasZero?' · 圆点为 0':''),
            style_class:'ls-weather-axis-rain'}));
        this._panel.add_child(legend);
        const plot=new St.DrawingArea({style_class:'ls-weather-plot',x_expand:true,height:layout.chartHeight,
            accessible_name:'当地时间的气温折线与降水柱；左轴摄氏度、右轴毫米，缺测留空。完整数值见分时详情。'});
        plot.connect('repaint',()=>{
            const [width,height]=plot.get_surface_size();
            const cr=plot.get_context();
            try {
                const color=plot.get_theme_node().get_foreground_color();
                const ink=(alpha=1)=>cr.setSourceRGBA(color.red/255,color.green/255,color.blue/255,alpha);
                const warm=(alpha=1)=>cr.setSourceRGBA(.96,.57,.19,alpha);
                const blue=(alpha=1)=>cr.setSourceRGBA(.12,.64,.83,alpha);
                const left=42,right=width-42,top=13,bottom=height-38;
                if(right<left+20||bottom<top+20)return;
                const px=at=>left+(right-left)*(at-from)/(to-from);
                const position=(axis,value)=>bottom-(bottom-top)*(value-axis.low)/(axis.high-axis.low);
                const HOUR=3600000;
                cr.selectFontFace('sans-serif',Cairo.FontSlant.NORMAL,Cairo.FontWeight.NORMAL);
                cr.setFontSize(12);
                for(let i=0;i<3;i++){
                    const y=bottom-(bottom-top)*i/2;
                    cr.setLineWidth(1);ink(.2);cr.moveTo(left,y);cr.lineTo(right,y);cr.stroke();
                    if(temperature){
                        const value=temperature.low+(temperature.high-temperature.low)*i/2;
                        ink(.92);cr.moveTo(7,y+4);cr.showText(String(+value.toFixed(1)));
                    }
                    if(rain){
                        const value=rain.low+(rain.high-rain.low)*i/2;
                        ink(.92);cr.moveTo(right+9,y+4);cr.showText(String(+value.toFixed(1)));
                    }
                }
                const step=(width<410?6:4)*HOUR;
                const day=Math.floor(from/(24*HOUR))*24*HOUR;
                const first=day+Math.ceil((from-day)/step)*step;
                for(let at=first;at<=to;at+=step){
                    const x=px(at),local=new Date(at).toISOString();
                    cr.setLineWidth(1);ink(.16);cr.moveTo(x,top);cr.lineTo(x,bottom);cr.stroke();
                    const tx=Math.max(left-12,Math.min(right-27,x-15));
                    ink(.88);cr.moveTo(tx,bottom+16);cr.showText(local.slice(11,16));
                    if(local.slice(11,16)==='00:00'){cr.moveTo(tx,bottom+31);cr.showText(local.slice(5,10));}
                }
                if(temperature?.low<0&&temperature.high>0){
                    const zero=position(temperature,0);
                    warm(.7);cr.setLineWidth(1);
                    for(let x=left;x<right;x+=7){cr.moveTo(x,zero);cr.lineTo(Math.min(x+3,right),zero);}
                    cr.stroke();
                }
                if(rain){
                    blue(.83);
                    const bar=Math.min(20,Math.max(3,(right-left)*rain.intervalHours/24*.42));
                    for(const {at,value} of rain.known){
                        const x=px(at),y=position(rain,value);
                        if(value===0){cr.arc(x,bottom,2.8,0,Math.PI*2);cr.fill();}
                        else {const x0=Math.max(left,x-bar/2);cr.rectangle(x0,y,Math.min(right,x+bar/2)-x0,Math.max(1,bottom-y));cr.fill();}
                    }
                }
                if(temperature){
                    warm();
                    cr.setLineWidth(2.4);
                    for(const line of temperature.series){
                        for(let i=0;i<line.length;i++){
                            const {at,value}=line[i];
                            if(i===0)cr.moveTo(px(at),position(temperature,value));
                            else cr.lineTo(px(at),position(temperature,value));
                        }
                        cr.stroke();
                        for(const {at,value} of line){cr.arc(px(at),position(temperature,value),3.1,0,Math.PI*2);cr.fill();}
                    }
                }
            }finally{
                cr.$dispose();
            }
        });
        this._panel.add_child(plot);
    }

    _addForecastSwitch() {
        const menu=new St.BoxLayout({style_class:'ls-weather-view-switch',x_expand:true});
        for(const [id,name] of [['trend','趋势图'],['detail','分时详情']]){
            const button=this._makePill(name,this._weatherView===id,()=>{
                this._weatherView=id;
                this.refresh();
                this._onLayoutChanged?.();
            });
            button._weatherViewId=id;
            button.x_expand=true;
            menu.add_child(button);
        }
        this._panel.add_child(menu);
        for(const button of menu.get_children())
            if(this._restoreWeatherViewFocus===button._weatherViewId)button.grab_key_focus();
    }

    _renderWeather() {
        const w=this._handlers.getToolState?.()?.weather;
        const hasWeather = w && Number.isFinite(w.temperatureC);
        const city=(w?.city||(this._config?.islandWeatherCity==='auto:device'?'设备定位':this._config?.islandWeatherCity)||'自动定位').slice(0,40);
        const sourceTag = [w?.locationMethod==='device'?'设备定位':'', w?.source||'天气'].filter(Boolean).join(' · ');
        this._addHeader(city,new St.Label({text:sourceTag,style_class:'ls-island-tool-sub'}));
        if(!hasWeather){
            const errMsg = w?.locationError || '天气待更新 · 请检查城市与网络';
            const lbl = new St.Label({text:errMsg,style_class:'ls-island-tool-sub'});
            lbl.clutter_text.line_wrap = true;
            this._panel.add_child(lbl);
            this._panel.add_child(this._makePill('刷新',false,()=>this._handlers.refreshWeather?.()));
            return;
        }
        const label=(text,style='ls-island-tool-sub')=>new St.Label({text:String(text),style_class:style,x_align:Clutter.ActorAlign.CENTER});
        const fmt=(n,unit='')=>Number.isFinite(n)?n+unit:'—';
        const icon=(name,size)=>new St.Icon({icon_name:name,icon_size:size,style:'color: '+idleWeatherColor(name)+';'});
        const layout=this._weatherLayout();
        if(layout.short)this._panel.add_style_class_name('ls-weather-short');
        else this._panel.remove_style_class_name('ls-weather-short');
        const mode=this._weatherMode==='ride'?'ride':forecastMode(this._weatherMode||this._config.islandWeatherCardMode||'auto',w);
        this._addWeatherHero(w,mode,layout,fmt,icon);
        const tabs=new St.BoxLayout({style_class:'ls-island-tool-row'});
        for(const [id,name] of [['current','实况'],['hourly','未来24小时'],['weekly','未来7天'],['ride','骑行']]) {
            const btn=this._makePill(name,mode===id,()=>{this._weatherMode=id;this.refresh();this._onLayoutChanged?.();});
            // Always allow opening tabs; show a truthful empty state instead of a dead button.
            tabs.add_child(btn);
        }
        this._panel.add_child(tabs);
        if(mode==='ride') {
            const slots=rideWindow(w);
            this._panel.add_child(label('未来两小时 · '+(w.hourlySource||w.source||'天气')));
            if(!slots.length)this._panel.add_child(label('暂无对应时段的逐小时预报'));
            for(const x of slots) {
                this._panel.add_child(label([x.time.slice(11,16), fmt(x.temperature,'°'),
                    '风 '+fmt(x.windSpeed,'m/s'),'雨 '+fmt(x.precipitation,'mm'),
                    fmt(x.probability,'%'),'UV '+fmt(x.uv)].join('   ')));
            }
            const rain=(w.showers||[]).filter(x=>{
                const delta=Date.parse(x.time+'Z')-Date.now()-w.utcOffsetSeconds*1000;
                return delta>0 && delta<=7200000;
            });
            if(rain.length) {
                this._panel.add_child(label('Open-Meteo · 每15分钟降水量（mm）'));
                for(let i=0;i<rain.length;i+=4)
                    this._panel.add_child(label(rain.slice(i,i+4).map(x=>x.time.slice(11,16)+' '+x.mm).join('    ')));
            } else this._panel.add_child(label('暂无 15 分钟降水数据'));
        } else if(mode==='current') {
            const daylight=daylightPercent(w);
            if(daylight!==null)this._panel.add_child(label('日照进度  '+ '━'.repeat(Math.round(daylight/5))+'●'+'─'.repeat(20-Math.round(daylight/5))+'  '+daylight+'%'));
            if(w.samples?.length>1)this._panel.add_child(label('近期气温  '+trendBars(w.samples.slice(-24).map(x=>x.temp))));
            this._panel.add_child(label('日出 '+(w.sunrise||'—')+'   日落 '+(w.sunset||'—')+'   '+(w.windDirection||'')+' '+(w.windPower||fmt(w.windSpeed,'m/s'))));
            this._panel.add_child(label('今日 '+fmt(w.minTempC,'°')+' / '+fmt(w.maxTempC,'°')));
            if(w.alertText)this._panel.add_child(label(w.alertText.slice(0,80)));
        } else {
            const days=mode==='weekly';
            const data=days?w.daily||[]:futureWeatherSlots(w);
            if(!data.length){
                const empty=label(days?'本站暂未发布逐日数据':w.hourlyUnavailable||'本站暂未发布分时数据，可刷新重试');
                empty.clutter_text.line_wrap=true;
                this._panel.add_child(empty);
            }else if(!days&&this._weatherView!=='detail'){
                this._addForecastChart(w,layout);
            }else{
            const sc=new St.ScrollView({hscrollbar_policy:St.PolicyType.AUTOMATIC,vscrollbar_policy:St.PolicyType.NEVER,overlay_scrollbars:true,x_expand:true});
            const strip=new St.BoxLayout({style_class:'ls-island-weather-forecast'});
            for(const item of data.slice(0,days?7:24)) {
                const col=new St.BoxLayout({orientation:Clutter.Orientation.VERTICAL,style_class:'ls-island-weather-column'});
                col.add_child(label(days?item.date.slice(5):((item.time.slice(0,10)!==data[0].time.slice(0,10)?'次日 ':'')+item.time.slice(11,16))));
                const name=weatherIcon(item.description||'');
                col.add_child(icon(name,layout.short?18:24));
                if(!days&&layout.short)
                    col.add_child(label(fmt(item.temperature,'°')+' · '+(item.description||'—'),'ls-island-weather-value'));
                else {
                    col.add_child(label(item.description||'—'));
                    col.add_child(label(days?fmt(item.high,'°')+' / '+fmt(item.low,'°'):fmt(item.temperature,'°'),'ls-island-weather-value'));
                }
                if(days)col.add_child(label(item.nightDescription||''));
                col.add_child(label([item.wind,item.windPower||(!days&&Number.isFinite(item.windSpeed)?item.windSpeed+'m/s':'')].filter(Boolean).join(' ')||'—'));
                col.add_child(label('雨 '+fmt(item.precipitation,'mm')+(Number.isFinite(item.probability)?' · '+item.probability+'%':'')));
                if(!days)col.add_child(label('湿 '+fmt(item.humidity,'%')));
                strip.add_child(col);
            }
            sc.set_child(strip);
            this._panel.add_child(sc);
            }
            if(!days)this._addForecastSwitch();
            if(data.length){
                const source=(days?w.dailySource:w.hourlySource)||w.source;
                this._panel.add_child(label('数据来源：'+source+(!days&&w.hourlyCached?' · 上次缓存':'')));
            }
        }
        const age=Math.max(0,Math.floor((Date.now()-w.updatedAtMs)/60000));
        const footer=new St.BoxLayout({style_class:'ls-island-tool-row'});
        const conditionNote=w.conditionSource==='中央气象台预报'?' · 天气现象为时段预测':w.conditionSource==='Open-Meteo 模式估计'?' · 天气现象为模式估计':'';
        const status=label((w.offline?'离线 · ':w.retrying?'重试中 · ':'')+(w.observedAt?'数据 '+w.observedAt+' · ':'')+'获取于 '+age+' 分钟前'+conditionNote);
        status.x_expand=true;status.clutter_text.ellipsize=Pango.EllipsizeMode.END;
        footer.add_child(status);
        footer.add_child(this._makePill('刷新',false,()=>this._handlers.refreshWeather?.()));
        this._panel.add_child(footer);
    }

    _renderHistory() {
        const list = this._handlers.getRecentDismissed?.() || [];
        this._addHeader(`最近已关闭通知 (${list.length})`);
        if (list.length === 0) {
            this._panel.add_child(new St.Label({text: '暂无误关记录（仅内存暂存，不写盘）', style_class: 'ls-island-tool-sub'}));
            return;
        }
        for (const item of list.slice(0, 4)) {
            const row = new St.BoxLayout({style_class: 'ls-island-drop-item', y_align: Clutter.ActorAlign.CENTER});
            const lbl = new St.Label({
                text: `${item.appName ? `${item.appName}: ` : ''}${item.title || item.body}`,
                style_class: 'ls-island-tool-sub',
                x_expand: true,
            });
            lbl.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            row.add_child(lbl);
            row.add_child(this._makePill('恢复', false, () => {
                this._handlers.restoreDismissed?.(item.id);
                this.refresh();
            }));
            this._panel.add_child(row);
        }
    }

    showPinnedScreenshot(filePath) {
        if (!filePath || !GLib.file_test(filePath, GLib.FileTest.EXISTS))
            return;
        let uri = '';
        try {
            uri = Gio.File.new_for_path(filePath).get_uri();
        } catch (_e) {
            return;
        }
        let imgW = 280;
        let imgH = 176;
        const win = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'ls-island-pin-win',
            reactive: true,
        });
        const img = new St.Widget({
            style: `background-image: url("${uri}"); background-size: contain; background-repeat: no-repeat; width: ${imgW}px; height: ${imgH}px; border-radius: 10px;`,
            reactive: true,
        });
        const closeBtn = new St.Button({
            style_class: 'ls-island-pin-close',
            child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 12}),
            reactive: true,
            x_align: Clutter.ActorAlign.END,
        });

        const monitor = Main.layoutManager.primaryMonitor ?? Main.layoutManager.currentMonitor;
        win.set_position((monitor?.x || 0) + Math.max(40, (monitor?.width || 1280) - imgW - 40), (monitor?.y || 0) + 72);

        let dragging = false;
        let dragOffsetX = 0;
        let dragOffsetY = 0;
        let stageId = 0;

        const disposePin = () => {
            if (stageId) {
                global.stage.disconnect(stageId);
                stageId = 0;
            }
            if (this._pinnedWins.has(disposePin)) {
                this._pinnedWins.delete(disposePin);
                Main.layoutManager.removeChrome(win);
                win.destroy();
            }
        };

        let lastPressMs = 0;
        closeBtn.connect('clicked', disposePin);
        win.connect('button-press-event', (_a, ev) => {
            if (ev.get_button() !== Clutter.BUTTON_PRIMARY)
                return Clutter.EVENT_PROPAGATE;
            const rawCount = typeof ev.get_click_count === 'function' ? ev.get_click_count() : 0;
            const nowMs = Number(ev.get_time?.() || 0) || Math.floor(GLib.get_monotonic_time() / 1000);
            if (rawCount >= 2 || (lastPressMs > 0 && nowMs >= lastPressMs && (nowMs - lastPressMs) <= 380)) {
                lastPressMs = 0;
                disposePin();
                return Clutter.EVENT_STOP;
            }
            lastPressMs = nowMs;
            dragging = true;
            const [sx, sy] = ev.get_coords();
            dragOffsetX = sx - win.x;
            dragOffsetY = sy - win.y;
            if (!stageId) {
                stageId = global.stage.connect('captured-event', (_st, sev) => {
                    if (!dragging)
                        return Clutter.EVENT_PROPAGATE;
                    const t = sev.type();
                    if (t === Clutter.EventType.MOTION) {
                        const [mx, my] = sev.get_coords();
                        win.set_position(Math.round(mx - dragOffsetX), Math.round(my - dragOffsetY));
                        return Clutter.EVENT_STOP;
                    }
                    if (t === Clutter.EventType.BUTTON_RELEASE) {
                        dragging = false;
                        if (stageId) {
                            global.stage.disconnect(stageId);
                            stageId = 0;
                        }
                        return Clutter.EVENT_STOP;
                    }
                    return Clutter.EVENT_PROPAGATE;
                });
            }
            return Clutter.EVENT_STOP;
        });

        win.connect('scroll-event', (_a, ev) => {
            const dir = ev.get_scroll_direction();
            const scaleDelta = dir === Clutter.ScrollDirection.UP ? 1.1 : (dir === Clutter.ScrollDirection.DOWN ? 0.9 : 1);
            if (scaleDelta !== 1) {
                imgW = Math.round(Math.max(160, Math.min(620, imgW * scaleDelta)));
                imgH = Math.round(Math.max(100, Math.min(400, imgH * scaleDelta)));
                img.set_style(`background-image: url("${uri}"); background-size: contain; background-repeat: no-repeat; width: ${imgW}px; height: ${imgH}px; border-radius: 10px;`);
            }
            return Clutter.EVENT_STOP;
        });

        win.add_child(closeBtn);
        win.add_child(img);
        this._pinnedWins.add(disposePin);
        Main.layoutManager.addTopChrome(win, {affectsStruts: false, trackFullscreen: true});
    }

    destroy() {
        this.closeTool();
        for (const fn of [...this._pinnedWins])
            fn();
        this._pinnedWins.clear();
    }
}
