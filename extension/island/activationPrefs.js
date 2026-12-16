// SPDX-License-Identifier: GPL-3.0-or-later
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk';
import {desktopKey,parseActivationRules,parseAppearanceRules} from './activationLogic.js';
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
    const STYLE_KEY='island-activation-style-rules',DURATION_KEY='island-activation-duration-rules';
    reset.connect('clicked',()=>{for(const key of [KEY,STYLE_KEY,DURATION_KEY])if(settings.settings_schema.has_key(key))settings.reset(key);});searchRow.add_suffix(reset);apps.add(searchRow);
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
            const appearance=new Map([[STYLE_KEY,parseAppearanceRules(settings.settings_schema.has_key(STYLE_KEY)?settings.get_strv(STYLE_KEY):[],'style')],[DURATION_KEY,parseAppearanceRules(settings.settings_schema.has_key(DURATION_KEY)?settings.get_strv(DURATION_KEY):[],'duration')]]);
            for(const key of new Set([...rules.keys(),...appearance.get(STYLE_KEY).keys(),...appearance.get(DURATION_KEY).keys()]))if(!all.has(key))all.set(key,[key,key]);
            const q=search.text.toLowerCase().trim();
            const sorted=[...all].sort((a,b)=>Number(rules.has(b[0]))-Number(rules.has(a[0]))||a[1][0].localeCompare(b[1][0]));
            for(const [key,[name,raw]] of sorted) {
                if(q&&!name.toLowerCase().includes(q)&&!raw.toLowerCase().includes(q))continue;
                const expander=new Adw.ExpanderRow({title:name,subtitle:raw});
                const row=new Adw.ActionRow({title:'唤起方式'});
                const dd=new Gtk.DropDown({model:Gtk.StringList.new(labels),valign:Gtk.Align.CENTER,selected:modes.indexOf(rules.get(key)||'default')});
                dd.connect('notify::selected',()=>{
                    if(rebuilding||!modes[dd.selected])return;
                    const current=parseActivationRules(settings.get_strv(KEY)),mode=modes[dd.selected];
                    if(mode==='default')current.delete(key);else current.set(key,mode);
                    settings.set_strv(KEY,[...current].map(([k,v])=>k+'='+v));
                });
                row.add_suffix(dd);expander.add_row(row);
                for(const [setting,caption,values,labels,kind] of [[STYLE_KEY,'动画样式',['default','scale','liquid','slide','fade'],['继承全局','缩放','液态','位移','淡入'],'style'],[DURATION_KEY,'动画时长',['default','100','140','180','220','300','400'],['继承全局','100 ms','140 ms','180 ms','220 ms','300 ms','400 ms'],'duration']]){
                    if(!settings.settings_schema.has_key(setting))continue;
                    const current=String(appearance.get(setting).get(key)??'default');
                    if(!values.includes(current)){values.push(current);labels.push(current+' ms');}
                    const choice=new Adw.ComboRow({title:caption,model:Gtk.StringList.new(labels),selected:values.indexOf(current)});
                    choice.connect('notify::selected',()=>{
                        if(rebuilding||!values[choice.selected])return;
                        const map=parseAppearanceRules(settings.get_strv(setting),kind),value=values[choice.selected];
                        if(value==='default')map.delete(key);else map.set(key,value);
                        settings.set_strv(setting,[...map].map(([k,v])=>k+'='+v));
                    });
                    expander.add_row(choice);
                }
                list.append(expander);
            }
        } finally {rebuilding=false;}
    };
    search.connect('search-changed',rebuild);
    const ids=[KEY,STYLE_KEY,DURATION_KEY].filter(k=>settings.settings_schema.has_key(k)).map(k=>settings.connect('changed::'+k,rebuild));
    window.connect('close-request',()=>{for(const id of ids)settings.disconnect(id);return false;});
    rebuild();page.add(apps);window.add(page);
}
