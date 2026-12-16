import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import {shouldToastDbusActivity} from '../islandLogic.js';
import {sanitizeActivation} from '../activationLogic.js';
import {AgentActivityRegistry,agentError} from '../agentProtocol.js';

const ISLAND_BUS_NAME = 'io.github.lbg2002.LiquidShell';
const ISLAND_DBUS_PATH = '/io/github/lbg2002/LiquidShell/Island';

const ISLAND_IFACE_XML = `
<node>
  <interface name="io.github.lbg2002.LiquidShell.Island">
    <method name="GetApiInfo">
      <arg type="s" direction="out" name="infoJson"/>
    </method>
    <method name="BridgeRequest">
      <arg type="s" direction="in" name="requestJson"/>
      <arg type="s" direction="out" name="resultJson"/>
    </method>
    <method name="GetBridgeStatus">
      <arg type="s" direction="out" name="statusJson"/>
    </method>
    <signal name="BridgeEvent"><arg type="s" name="eventJson"/></signal>
    <method name="UpsertActivity">
      <arg type="s" direction="in" name="appId"/>
      <arg type="s" direction="in" name="payloadJson"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ClearActivity">
      <arg type="s" direction="in" name="appId"/>
      <arg type="b" direction="out" name="ok"/>
    </method>
    <method name="ListActivities">
      <arg type="s" direction="out" name="activitiesJson"/>
    </method>
    <method name="AgentActivity">
      <arg type="s" direction="in" name="requestJson"/>
      <arg type="s" direction="out" name="resultJson"/>
    </method>
    <method name="AgentWait">
      <arg type="s" direction="in" name="requestJson"/>
      <arg type="s" direction="out" name="resultJson"/>
    </method>
    <method name="SendTestActivity">
      <arg type="b" direction="out" name="ok"/>
    </method>
    <signal name="ActionInvoked">
      <arg type="s" name="appId"/>
      <arg type="s" name="actionId"/>
    </signal>
    <signal name="DirectActivate">
      <arg type="s" name="appId"/>
      <arg type="s" name="actionId"/>
    </signal>
    <signal name="ActivityDismissed">
      <arg type="s" name="appId"/>
      <arg type="s" name="reason"/>
    </signal>
    <signal name="AlertReceived">
      <arg type="s" name="appName"/>
      <arg type="s" name="title"/>
      <arg type="s" name="body"/>
      <arg type="u" name="serial"/>
    </signal>
    <signal name="ReplySubmitted">
      <arg type="s" name="appId"/>
      <arg type="s" name="replyText"/>
    </signal>
    <signal name="AlertDismissed">
      <arg type="s" name="appName"/>
      <arg type="s" name="title"/>
    </signal>
  </interface>
</node>`;

const VALID_KINDS = new Set(['media', 'status', 'progress', 'timer', 'alert']);

export class DbusActivityProvider {
    constructor(onChangedOrOpts) {
        if (typeof onChangedOrOpts === 'function') {
            this._onChanged = onChangedOrOpts;
            this._onToastActivity = null;
        } else {
            this._onChanged = onChangedOrOpts?.onChanged ?? null;
            this._onToastActivity = onChangedOrOpts?.onToastActivity ?? null;
        }
        // Optional trusted injection; production has no credential loader yet.
        this._bridge = typeof onChangedOrOpts === 'object' ? onChangedOrOpts?.bridge ?? null : null;
        this._running = false;
        this._bridgeOwner = false;this._bridgeUnavailable=null;
        this._activities = new Map(); // appId -> record
        this._ttlTimers = new Map();  // appId -> sourceId
        this._dbusImpl = null;
        this._dbusNameId = 0;
        this._ownerSubId = 0;
        this._alertSerial = 0;
        this._agentWaiters=new Map();
        this._agentResultExpiryId=0;
        this._agents=new AgentActivityRegistry({
            put:(id,payload)=>this.upsertActivity(id,payload,''),
            remove:id=>this.dismissActivity(id,'cleared'),
        });
    }

    start() {
        if (this._running)
            return;
        this._running = true;

        this._dbusImpl = Gio.DBusExportedObject.wrapJSObject(ISLAND_IFACE_XML, this);
        this._dbusImpl.export(Gio.DBus.session, ISLAND_DBUS_PATH);
        this._dbusNameId = Gio.bus_own_name(
            Gio.BusType.SESSION,
            ISLAND_BUS_NAME,
            Gio.BusNameOwnerFlags.ALLOW_REPLACEMENT | Gio.BusNameOwnerFlags.REPLACE,
            null,
            () => {if(this._running)this._bridgeOwner=true;},
            () => {this._bridgeOwner=false;this._bridge?.revalidate();},
        );

        // Instant cleanup when a sender app quits or crashes (zero polling)
        this._ownerSubId = Gio.DBus.session.signal_subscribe(
            'org.freedesktop.DBus',
            'org.freedesktop.DBus',
            'NameOwnerChanged',
            '/org/freedesktop/DBus',
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (!this._running)
                    return;
                const [name, _oldOwner, newOwner] = params.deepUnpack();
                if (name===ISLAND_BUS_NAME && _oldOwner && _oldOwner!==newOwner && _oldOwner===Gio.DBus.session.get_unique_name()) {
                    // Lost the service name: do not accept new sessions via our old unique name.
                    this._bridgeOwner=false;
                    this._bridge?.revalidate();
                }
                if (!newOwner && name?.startsWith(':')) {
                    this._bridge?.ownerGone(name);
                    for(const [id,w] of this._agentWaiters)
                        if(w.sender===name)this._endAgentWait(id,null);
                    let removed = false;
                    for (const [appId, rec] of [...this._activities.entries()]) {
                        if (rec.sender === name && !rec.ephemeralTtl) {
                            removed = this._removeActivity(appId, 'owner-gone') || removed;
                        }
                    }
                    if (removed)
                        this._emit();
                }
            },
        );
    }

    bridgeOwner() {return this._running&&this._bridgeOwner?Gio.DBus.session.get_unique_name():null;}

    setBridgeUnavailable(reason){this._bridgeUnavailable=reason==='helper-unavailable'?reason:null;}
    setBridge(bridge) {
        this._bridgeUnavailable=null;
        if(this._bridge===bridge)return;
        this._bridge?.destroy();
        this._bridge=bridge;
    }

    emitBridgeEvent(dest,body) {
        if(!this.bridgeOwner())return;
        Gio.DBus.session.emit_signal(dest,ISLAND_DBUS_PATH,'io.github.lbg2002.LiquidShell.Island','BridgeEvent',new GLib.Variant('(s)',[JSON.stringify(body)]));
    }

    getActivities() {
        return Array.from(this._activities.values());
    }

    _emit() {
        if (this._running)
            this._onChanged?.(this.getActivities());
    }

    _emitDismissedSignal(appId, reason) {
        try {
            this._dbusImpl?.emit_signal(
                'ActivityDismissed',
                new GLib.Variant('(ss)', [appId, reason]),
            );
        } catch (_e) {
            // ignore when unexported
        }
    }

    _emitAlertSignal(appName, title, body) {
        try {
            this._alertSerial = (this._alertSerial + 1) >>> 0;
            this._dbusImpl?.emit_signal(
                'AlertReceived',
                new GLib.Variant('(sssu)', [
                    String(appName || ''),
                    String(title || ''),
                    String(body || ''),
                    this._alertSerial,
                ]),
            );
        } catch (_e) {
            // ignore when unexported
        }
    }

    getDirectActivation(appId, actionId) {
        const rec = this._activities.get(appId);
        if (!rec?.activation || !rec.sender || actionId !== rec.activation.actionId ||
            !rec.actions.some(a => a.id === actionId)) return null;
        return {...rec.activation, sender:rec.sender, appId};
    }

    emitDirectActivation(appId, actionId) {
        const request = this.getDirectActivation(appId, actionId);
        if (!request || !this._dbusImpl)
            return false;
        try {
            Gio.DBus.session.emit_signal(request.sender, ISLAND_DBUS_PATH,
                'io.github.lbg2002.LiquidShell.Island', 'DirectActivate',
                new GLib.Variant('(ss)', [appId, actionId]));
            return true;
        } catch (_e) { return false; }
    }

    emitAction(appId, actionId, generation) {
        if (!appId || !actionId)
            return false;
        if(appId.startsWith('agent:'))
            return this._agents.complete(appId,'action',actionId,generation);
        try {
            this._dbusImpl?.emit_signal(
                'ActionInvoked',
                new GLib.Variant('(ss)', [String(appId), String(actionId)]),
            );
        } catch (_e) {
            // ignore when unexported
        }
    }

    emitReply(appId, replyText, generation) {
        if(typeof appId==='string'&&appId.startsWith('agent:'))
            return this._agents.complete(appId,'reply',replyText,generation);
        if (typeof appId !== 'string' || !appId || typeof replyText !== 'string' ||
            !replyText.trim() || appId.includes('\0') || replyText.includes('\0') || !this._dbusImpl)
            return false;
        const rec = this._activities.get(appId);
        const destination = rec?.sender || '';
        if (!destination)
            return false;
        try {
            Gio.DBus.session.emit_signal(
                destination,
                ISLAND_DBUS_PATH,
                'io.github.lbg2002.LiquidShell.Island',
                'ReplySubmitted',
                new GLib.Variant('(ss)', [appId, replyText]),
            );
            return true;
        } catch (_error) {
            return false;
        }
    }

    _removeActivity(appId, reason) {
        const rec = this._activities.get(appId);
        if (!rec)
            return false;
        this._cancelTtl(appId);
        this._activities.delete(appId);
        this._agents.forget(appId,reason);
        this._scheduleAgentResultExpiry();
        this._flushAgentWait(appId);
        this._emitDismissedSignal(appId, reason);
        if (rec.kind === 'alert') {
            try {
                this._dbusImpl?.emit_signal('AlertDismissed',
                    new GLib.Variant('(ss)', [rec.sourceLabel || appId, rec.title]));
            } catch (_error) {
                return true;
            }
        }
        return true;
    }

    dismissActivity(appId, reason = 'user') {
        const ok = this._removeActivity(appId, reason);
        if (ok)
            this._emit();
        return ok;
    }

    _cancelTtl(appId) {
        const id = this._ttlTimers.get(appId);
        if (id) {
            GLib.source_remove(id);
            this._ttlTimers.delete(appId);
        }
    }

    _sanitizeActions(rawActions) {
        if (!Array.isArray(rawActions))
            return [];
        const out = [];
        for (const item of rawActions.slice(0, 4)) {
            if (!item || typeof item !== 'object')
                continue;
            const id = typeof item.id === 'string' ? item.id.trim() : '';
            const label = typeof item.label === 'string' ? item.label.trim() : '';
            if (!id || !label)
                continue;
            out.push({
                id,
                label,
                icon: typeof item.icon === 'string' ? item.icon.trim() : '',
            });
        }
        return out;
    }

    upsertActivity(appId, payload, sender = '') {
        if (!appId || typeof appId !== 'string' || !payload || typeof payload !== 'object')
            return false;

        const activation=sanitizeActivation(payload,appId,sender);
        const existing=this._activities.get(appId);
        // No caller can replace a protected activity registered by another sender.
        if(existing && existing.sender!==sender && (existing.activation||activation)) return false;
        const ttlMs = Number(payload.ttlMs) || 0;
        const hasTtl = ttlMs > 0 && ttlMs <= 600000;
        const rawKind = typeof payload.kind === 'string' ? payload.kind.trim().toLowerCase() : '';
        const progress = typeof payload.progress === 'number' && Number.isFinite(payload.progress)
            ? Math.max(0, Math.min(1, payload.progress))
            : undefined;

        const rec = {
            appId,
            sender,
            ephemeralTtl: hasTtl,
            kind: VALID_KINDS.has(rawKind) ? rawKind : 'dbus',
            mprisBusName: typeof payload.mprisBusName === 'string' ? payload.mprisBusName : '',
            desktopEntry: typeof payload.desktopEntry === 'string' ? payload.desktopEntry.trim() : '',
            title: typeof payload.title === 'string' ? payload.title.trim() : '',
            subtitle: typeof payload.subtitle === 'string' ? payload.subtitle.trim() : '',
            body: typeof payload.body === 'string' ? payload.body.trim() : '',
            lyric: typeof payload.lyric === 'string' ? payload.lyric.trim() : '',
            nextLyric: typeof payload.nextLyric === 'string' ? payload.nextLyric.trim() : '',
            coverUri: typeof payload.coverUri === 'string' ? payload.coverUri.trim() : '',
            coverPath: typeof payload.coverPath === 'string' ? payload.coverPath.trim() : '',
            iconName: typeof payload.iconName === 'string' ? payload.iconName.trim() : '',
            accentHex: typeof payload.accentHex === 'string' && /^#[0-9a-fA-F]{6}$/.test(payload.accentHex.trim())
                ? payload.accentHex.trim()
                : '',
            sourceLabel: typeof payload.sourceLabel === 'string' ? payload.sourceLabel.trim() : '',
            playing: typeof payload.playing === 'boolean' ? payload.playing : undefined,
            positionMs: typeof payload.positionMs === 'number' ? Math.max(0, payload.positionMs) : undefined,
            durationMs: typeof payload.durationMs === 'number' ? Math.max(0, payload.durationMs) : undefined,
            progress,
            countdownEndMs: Number.isFinite(payload.countdownEndMs) && payload.countdownEndMs >= 0
                ? payload.countdownEndMs : undefined,
            replyPlaceholder: typeof payload.replyPlaceholder === 'string' ? payload.replyPlaceholder.trim() : '',
            category: typeof payload.category === 'string' ? payload.category.trim() : '',
            windowHint: typeof payload.windowHint === 'string' ? payload.windowHint.trim() : '',
            activation,
            directActivation: activation?.version===0,
            actions: this._sanitizeActions(payload.actions),
            agentGeneration: appId.startsWith('agent:') ? payload.agentGeneration : undefined,
            agentProfile: appId.startsWith('agent:') ? payload.agentProfile : undefined,
            agentComponents: appId.startsWith('agent:') ? payload.components : undefined,
            agentInteraction: appId.startsWith('agent:') ? payload.interaction?.type : undefined,
            updatedAtMs: typeof payload.updatedAtMs === 'number' && payload.updatedAtMs > 0
                ? payload.updatedAtMs
                : Date.now(),
            priority: Number.isFinite(payload.priority) ? Number(payload.priority) : undefined,
        };
        const prev = this._activities.get(appId) || null;
        const renewal = Boolean(rec.agentGeneration && prev?.agentGeneration === rec.agentGeneration && payload.agentQuietRenewal);
        // Silent renewals keep their original sort time instead of stealing focus.
        if (renewal) rec.updatedAtMs = prev.updatedAtMs;
        const unchanged = renewal && JSON.stringify(prev) === JSON.stringify(rec);
        this._activities.set(appId, rec);

        try {
            if (!unchanged) this._emit();
            if (rec.kind === 'alert' && (rec.title || rec.body) &&
                !(appId.startsWith('agent:') && payload.silent === true))
                this._emitAlertSignal(rec.sourceLabel || rec.appId, rec.title, rec.body);
            if (shouldToastDbusActivity(prev, rec, payload))
                this._onToastActivity?.({id: `dbus:${appId}`, ...rec});
        } catch (error) {
            if (prev) this._activities.set(appId, prev);
            else this._activities.delete(appId);
            throw error;
        }
        this._cancelTtl(appId);
        if (hasTtl) {
            const tid = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ttlMs, () => {
                this._ttlTimers.delete(appId);
                this.dismissActivity(appId, 'expired');
                return GLib.SOURCE_REMOVE;
            });
            this._ttlTimers.set(appId, tid);
        }

        return true;
    }

    GetApiInfoAsync(_params, invocation) {
        const info = JSON.stringify({
            apiVersion: '1.3',
            name: 'Liquid Shell Island',
            busName: ISLAND_BUS_NAME,
            objectPath: ISLAND_DBUS_PATH,
            interface: 'io.github.lbg2002.LiquidShell.Island',
            capabilities: [
                'media-enrichment',
                'notifications',
                'alert-signal',
                'progress',
                'actions', 'pinplan-direct-activation-v1', 'island-activation-v1',
                'ttl',
                'multi-activity',
                'countdown',
                'reply-signal',
                'alert-dismissed-signal',
                'managed-agent-activities',
                'declarative-cards-v1',
                'checklist-component',
                'agent-task-aggregation',
                'quiet-renewal',
                'one-shot-interaction', 'multi-form-v1',
                'token-scoped-wait',
                'private-reply',
                'partial-update',
                'agent-token',
                'agent-config-cli',
                'weather-control',
                'island-control',
                ...(this.bridgeOwner()&&this._bridge?.status().enabled?['app-bridge-v1']:[]),
            ],
        });
        invocation.return_value(new GLib.Variant('(s)', [info]));
    }

    BridgeRequestAsync(params, invocation) {
        let result={ok:false,error:{code:'DISABLED'}};
        try {
            if(this.bridgeOwner() && this._bridge)
                result=this._bridge.request(invocation.get_sender(),params[0]);
        } catch { result={ok:false,error:{code:'INTERNAL'}}; }
        invocation.return_value(new GLib.Variant('(s)',[JSON.stringify(result)]));
    }

    GetBridgeStatusAsync(_params, invocation) {
        const status=this.bridgeOwner()&&this._bridge?this._bridge.status():{enabled:false,protocol:1,sessions:0,challenges:0,active:0,...(this.bridgeOwner()&&this._bridgeUnavailable?{reason:this._bridgeUnavailable}:{})};
        invocation.return_value(new GLib.Variant('(s)',[JSON.stringify(status)]));
    }

    UpsertActivityAsync(params, invocation) {
        const [appId, payloadJson] = params;
        let ok = false;
        try {
            if(typeof appId==='string'&&!appId.startsWith('agent:')){
                const parsed = JSON.parse(payloadJson);
                ok = this.upsertActivity(appId, parsed, invocation.get_sender() || '');
            }
        } catch (_e) {
            ok = false;
        }
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    }

    ClearActivityAsync(params, invocation) {
        const [appId] = params;
        const rec=this._activities.get(appId);
        const ok = typeof appId==='string'&&!appId.startsWith('agent:')&&
            (!rec?.activation||rec.sender===invocation.get_sender())&&this.dismissActivity(appId, 'cleared');
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    }

    AgentActivityAsync(params, invocation) {
        let result;
        try{
            const raw=params[0];
            result=typeof raw==='string'&&raw.length<=16384?
                this._agents.run(JSON.parse(raw)):agentError('INVALID','Request too large');
        }catch(error){
            // Do not log payload, tokens or user text. Only the exception class and stack.
            console.error('[Liquid Shell] Agent activity dispatch failed: '+(error?.name||'Error')+'\n'+(error?.stack||''));
            result=agentError('RENDER_FAILED','Desktop activity dispatch failed; see GNOME Shell journal');
        }
        invocation.return_value(new GLib.Variant('(s)',[JSON.stringify(result)]));
    }

    _scheduleAgentResultExpiry(){
        if(this._agentResultExpiryId){
            GLib.source_remove(this._agentResultExpiryId);
            this._agentResultExpiryId=0;
        }
        const next=this._agents.nextResultExpiry();
        if(!this._running||next===null)return;
        // One event-driven cleanup source for the entire retained-result cache.
        this._agentResultExpiryId=GLib.timeout_add(GLib.PRIORITY_DEFAULT,Math.max(1,Math.min(120000,Math.ceil(next-Date.now()))),()=>{
            this._agentResultExpiryId=0;
            this._scheduleAgentResultExpiry();
            return GLib.SOURCE_REMOVE;
        });
    }

    _returnAgent(invocation,result){
        try{invocation.return_value(new GLib.Variant('(s)',[JSON.stringify(result)]));}catch(_error){}
    }

    _endAgentWait(id,result){
        const w=this._agentWaiters.get(id);
        if(!w)return;
        this._agentWaiters.delete(id);
        if(w.timer)GLib.source_remove(w.timer);
        if(result)this._returnAgent(w.invocation,result);
    }

    _flushAgentWait(id){
        const w=this._agentWaiters.get(id);
        if(!w)return;
        const result=this._agents.run(w.request);
        if(!result.ok||result.status!=='pending')this._endAgentWait(id,result);
    }

    AgentWaitAsync(params,invocation){
        try{
            const raw=params[0];
            if(typeof raw!=='string'||raw.length>2048)throw Error('Invalid wait');
            const {id,token,waitMs}=JSON.parse(raw);
            if(!Number.isInteger(waitMs)||waitMs<0||waitMs>20000)throw Error('Invalid wait duration');
            const request={op:'result',id,token};
            const result=this._agents.run(request);
            if(!result.ok||result.status!=='pending'||waitMs===0){
                this._returnAgent(invocation,result);return;
            }
            const fullId='agent:'+id;
            if(this._agentWaiters.has(fullId)){
                this._returnAgent(invocation,agentError('BUSY','One waiter allowed per activity'));return;
            }
            const w={invocation,request,sender:invocation.get_sender(),timer:0};
            this._agentWaiters.set(fullId,w);
            w.timer=GLib.timeout_add(GLib.PRIORITY_DEFAULT,waitMs,()=>{
                w.timer=0;
                this._endAgentWait(fullId,this._agents.run(request));
                return GLib.SOURCE_REMOVE;
            });
        }catch(_error){this._returnAgent(invocation,agentError('INVALID','Invalid wait request'));}
    }

    ListActivitiesAsync(_params, invocation) {
        const json = JSON.stringify(this.getActivities());
        invocation.return_value(new GLib.Variant('(s)', [json]));
    }

    sendDemoActivity() {
        if (!this._running)
            return false;
        return this.upsertActivity('liquid-shell-demo', {
            kind: 'status',
            title: 'Liquid Shell · 灵动岛实时演示',
            subtitle: 'iOS 27 液态玻璃 · 双向 D-Bus 开放协议',
            body: '支持通用 MPRIS 播控、系统通知接管与任意第三方应用实时活动推送',
            lyric: '点击顶部胶囊原地展开，支持操作按钮与进度条',
            nextLyric: '开放接口：io.github.lbg2002.LiquidShell.Island',
            iconName: 'audio-x-generic-symbolic',
            accentHex: '#63D2FF',
            sourceLabel: 'Liquid Shell',
            playing: true,
            positionMs: 36000,
            durationMs: 180000,
            actions: [{id: 'ack', label: '知道了'}],
            updatedAtMs: Date.now(),
            priority: 95,
            ttlMs: 10000,
        });
    }

    SendTestActivityAsync(_params, invocation) {
        const ok = this.sendDemoActivity();
        invocation.return_value(new GLib.Variant('(b)', [ok]));
    }

    destroy() {
        this._bridge?.destroy();
        this._bridge=null;this._bridgeUnavailable=null;
        this._running = false;
        this._bridgeOwner=false;
        if(this._agentResultExpiryId){GLib.source_remove(this._agentResultExpiryId);this._agentResultExpiryId=0;}
        for(const id of [...this._agentWaiters.keys()])
            this._endAgentWait(id,{ok:true,id:id.slice(6),status:'unavailable',type:'terminal',reason:'disabled'});
        for (const tid of this._ttlTimers.values())
            GLib.source_remove(tid);
        this._ttlTimers.clear();

        if (this._ownerSubId) {
            Gio.DBus.session.signal_unsubscribe(this._ownerSubId);
            this._ownerSubId = 0;
        }
        if (this._dbusImpl) {
            this._dbusImpl.unexport();
            this._dbusImpl = null;
        }
        if (this._dbusNameId) {
            Gio.bus_unown_name(this._dbusNameId);
            this._dbusNameId = 0;
        }
        this._activities.clear();
        this._agents.clear();
    }
}
