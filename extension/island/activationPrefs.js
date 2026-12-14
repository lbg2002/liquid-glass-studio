// SPDX-License-Identifier: GPL-3.0-or-later
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk';
import {desktopKey,parseActivationRules} from './activationLogic.js';
const KEY='island-activation-app-rules';
const modes=['default','island','system','none'];
const labels=['继承全局','灵动岛展开','系统默认','无额外动画'];
export function addActivationPage(window,settings) {
    const page=new Adw.PreferencesPage({title:'应用唤起与动画',icon_name:'preferences-desktop-effects-symbolic'});
    const group=new Adw.PreferencesGroup({title:'全局唤起策略'});
    const enabled=new Adw.SwitchRow({title:'灵动岛应用唤起',subtitle:'可靠匹配窗口后才加入动画'});
    settings.bind('island-activation-enabled',enabled,'active',Gio.SettingsBindFlags.DEFAULT);
    group.add(enabled);
    const combo=(key,title,values,names)=>{
        const row=new Adw.ComboRow({title,model:Gtk.StringList.new(names)});
        const sync=()=>row.set_selected(Math.max(0,values.indexOf(settings.get_string(key))));
        sync();row.connect('notify::selected',()=>{if(values[row.selected])settings.set_string(key,values[row.selected]);});
        const id=settings.connect('changed::'+key,sync);
        window.connect('close-request',()=>{settings.disconnect(id);return false;});
        group.add(row);
    };
    combo('island-activation-mode','默认唤起方式',modes.slice(1),labels.slice(1));
    combo('island-activation-style','应用展开动画',['scale','liquid','slide','fade'],['缩放展开','液态拉伸','平滑位移','淡入展开']);
    const spin=new Adw.SpinRow({title:'动画时长（ms）',adjustment:new Gtk.Adjustment({lower:100,upper:400,step_increment:10,page_increment:50}),digits:0});
    // Explicit int conversion (SpinRow.value is a double).
    spin.value=settings.get_int('island-activation-duration-ms');
    spin.connect('notify::value',()=>settings.set_int('island-activation-duration-ms',Math.round(spin.value)));
    group.add(spin);page.add(group);
    const apps=new Adw.PreferencesGroup({title:'应用独立规则'});
    const search=new Gtk.SearchEntry({placeholder_text:'搜索应用或 desktop ID'});
    const searchRow=new Adw.ActionRow({title:'搜索'});
    searchRow.add_suffix(search);
    const reset=new Gtk.Button({icon_name:'edit-undo-symbolic',valign:Gtk.Align.CENTER,tooltip_text:'清空应用规则'});
    reset.connect('clicked',()=>settings.reset(KEY));searchRow.add_suffix(reset);apps.add(searchRow);
    const addRow=new Adw.ActionRow({title:'手动添加 desktop ID'});
    const input=new Gtk.Entry({placeholder_text:'org.example.App.desktop',valign:Gtk.Align.CENTER});
    const add=new Gtk.Button({label:'添加',valign:Gtk.Align.CENTER});
    const addRule=()=>{const key=desktopKey(input.text);if(!key)return;const rules=parseActivationRules(settings.get_strv(KEY));rules.set(key,'island');settings.set_strv(KEY,[...rules].map(([k,v])=>k+'='+v));input.text='';};
    add.connect('clicked',addRule);input.connect('activate',addRule);addRow.add_suffix(input);addRow.add_suffix(add);apps.add(addRow);
    const catalog=new Map();
    for(const info of Gio.AppInfo.get_all()) {
        const raw=info.get_id(),key=desktopKey(raw);
        if(key&&info.should_show())catalog.set(key,[info.get_display_name(),raw]);
    }
    const list=new Gtk.ListBox({selection_mode:Gtk.SelectionMode.NONE,css_classes:['boxed-list']});apps.add(list);
    let rebuilding=false;
    const rebuild=()=>{
        rebuilding=true;
        try {
            while(list.get_first_child())list.remove(list.get_first_child());
            const rules=parseActivationRules(settings.get_strv(KEY)),all=new Map(catalog);
            for(const key of rules.keys())if(!all.has(key))all.set(key,[key,key]);
            const q=search.text.toLowerCase().trim();
            const sorted=[...all].sort((a,b)=>Number(rules.has(b[0]))-Number(rules.has(a[0]))||a[1][0].localeCompare(b[1][0]));
            for(const [key,[name,raw]] of sorted) {
                if(q&&!name.toLowerCase().includes(q)&&!raw.toLowerCase().includes(q))continue;
                const row=new Adw.ActionRow({title:name,subtitle:raw});
                const dd=new Gtk.DropDown({model:Gtk.StringList.new(labels),valign:Gtk.Align.CENTER,selected:modes.indexOf(rules.get(key)||'default')});
                dd.connect('notify::selected',()=>{
                    if(rebuilding||!modes[dd.selected])return;
                    const current=parseActivationRules(settings.get_strv(KEY)),mode=modes[dd.selected];
                    if(mode==='default')current.delete(key);else current.set(key,mode);
                    settings.set_strv(KEY,[...current].map(([k,v])=>k+'='+v));
                });
                row.add_suffix(dd);list.append(row);
            }
        } finally {rebuilding=false;}
    };
    search.connect('search-changed',rebuild);
    const id=settings.connect('changed::'+KEY,rebuild);
    window.connect('close-request',()=>{settings.disconnect(id);return false;});
    rebuild();page.add(apps);window.add(page);
}
