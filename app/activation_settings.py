# SPDX-License-Identifier: GPL-3.0-or-later
"""Searchable, exact desktop-ID activation rules; no shell calls or polling."""
import re
from gi.repository import Adw, Gio, Gtk

KEY='island-activation-app-rules'
STYLE_KEY='island-activation-style-rules'
DURATION_KEY='island-activation-duration-rules'
STYLES=('default','scale','liquid','slide','fade')
STYLE_LABELS=('继承全局','缩放','液态','位移','淡入')
DURATIONS=('default','100','140','180','220','300','400')
DURATION_LABELS=('继承全局','100 ms','140 ms','180 ms','220 ms','300 ms','400 ms')
MODES=('default','island','system','none')
LABELS=('继承全局','灵动岛展开','系统默认','无额外动画')


def key_of(value):
    raw=value.strip()
    return re.sub(r'\.desktop$','',raw,flags=re.I).lower() if re.fullmatch(r'[A-Za-z0-9_.-]{1,255}',raw) else ''


def read_rules(settings):
    result={}
    for item in settings.get_strv(KEY)[:2048]:
        key,sep,mode=item.partition('=')
        key=key_of(key)
        if sep and key and mode in MODES[1:]:
            result[key]=mode
    return result


def read_appearance(settings,key):
    result={}
    if not settings.props.settings_schema.has_key(key):return result
    for item in settings.get_strv(key)[:2048]:
        raw,sep,value=item.partition('=')
        app=key_of(raw)
        if not sep or not app:continue
        if key==STYLE_KEY and value in STYLES[1:]:result[app]=value
        if key==DURATION_KEY and re.fullmatch(r'[1-4][0-9]{2}',value) and 100<=int(value)<=400:result[app]=value
    return result

def write_appearance(settings,key,app,value):
    if not settings.props.settings_schema.has_key(key):return
    rules=read_appearance(settings,key)
    if value=='default':rules.pop(app,None)
    else:rules[app]=value
    settings.set_strv(key,[f'{a}={v}' for a,v in rules.items()])

def build_activation_group(settings):
    group=Adw.PreferencesGroup(title='应用唤起与动画')
    switch=Adw.SwitchRow(title='从灵动岛唤起应用',subtitle='保留通知原有动作，仅在可靠窗口匹配时加入过渡')
    settings.bind('island-activation-enabled',switch,'active',Gio.SettingsBindFlags.DEFAULT)
    group.add(switch)
    def combo(key,title,values,labels):
        row=Adw.ComboRow(title=title,model=Gtk.StringList.new(labels))
        def sync(*_):
            current=settings.get_string(key)
            row.set_selected(values.index(current) if current in values else 0)
        sync()
        row.connect('notify::selected',lambda w,_: settings.set_string(key,values[w.get_selected()]) if w.get_selected()<len(values) else None)
        # UI also reflects resets/imports while the settings page is open.
        settings.connect('changed::'+key,sync)
        group.add(row)
    combo('island-activation-mode','默认唤起方式',MODES[1:],LABELS[1:])
    combo('island-activation-style','应用展开动画',('scale','liquid','slide','fade'),('缩放展开','液态拉伸','平滑位移','淡入展开'))
    spin=Adw.SpinRow(title='动画时长（ms）',adjustment=Gtk.Adjustment(lower=100,upper=400,step_increment=10,page_increment=50),digits=0)
    spin.set_value(settings.get_int('island-activation-duration-ms'))
    spin.connect('notify::value',lambda w,_:settings.set_int('island-activation-duration-ms',round(w.get_value())))
    settings.connect('changed::island-activation-duration-ms',lambda *_:spin.set_value(settings.get_int('island-activation-duration-ms')))
    group.add(spin)
    search=Gtk.SearchEntry(placeholder_text='搜索已安装应用或 desktop ID')
    row=Adw.ActionRow(title='应用独立规则')
    row.add_suffix(search)
    reset=Gtk.Button(icon_name='edit-undo-symbolic',valign=Gtk.Align.CENTER,tooltip_text='清空应用独立规则')
    def reset_all(*_):
        for key in (KEY,STYLE_KEY,DURATION_KEY):
            if settings.props.settings_schema.has_key(key):settings.reset(key)
    reset.connect('clicked',reset_all)
    row.add_suffix(reset);group.add(row)
    add_row=Adw.ActionRow(title='手动添加 desktop ID',subtitle='用于尚未出现在本机应用目录中的程序')
    entry=Gtk.Entry(placeholder_text='org.example.App.desktop',valign=Gtk.Align.CENTER)
    add=Gtk.Button(label='添加',valign=Gtk.Align.CENTER)
    def add_rule(*_):
        key=key_of(entry.get_text())
        if not key:return
        rules=read_rules(settings);rules[key]='island'
        settings.set_strv(KEY,[f'{k}={m}' for k,m in rules.items()]);entry.set_text('')
    add.connect('clicked',add_rule);entry.connect('activate',add_rule)
    add_row.add_suffix(entry);add_row.add_suffix(add);group.add(add_row)
    listing=Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE,css_classes=['boxed-list'])
    group.add(listing)
    catalog={}
    for info in Gio.AppInfo.get_all():
        raw=info.get_id() or ''
        key=key_of(raw)
        if key and info.should_show():
            catalog[key]=(info.get_display_name(),raw)
    rebuilding=False
    def rebuild(*_):
        nonlocal rebuilding
        rebuilding=True
        try:
            while child:=listing.get_first_child():
                listing.remove(child)
            rules=read_rules(settings)
            appearance={k:read_appearance(settings,k) for k in (STYLE_KEY,DURATION_KEY)}
            all_apps={**catalog,**{k:(k,k) for k in set(rules)|set(appearance[STYLE_KEY])|set(appearance[DURATION_KEY]) if k not in catalog}}
            query=search.get_text().strip().lower()
            found=sorted(all_apps.items(),key=lambda x:(x[0] not in rules,x[1][0].lower()))
            for key,(name,raw) in found:
                if query and query not in name.lower() and query not in raw.lower():continue
                item=Adw.ActionRow(title='唤起方式')
                dd=Gtk.DropDown(model=Gtk.StringList.new(LABELS),valign=Gtk.Align.CENTER)
                dd.set_selected(MODES.index(rules.get(key,'default')))
                def change(w,_,k=key):
                    if rebuilding or w.get_selected()>=len(MODES):return
                    current=read_rules(settings)
                    mode=MODES[w.get_selected()]
                    if mode=='default':current.pop(k,None)
                    else:current[k]=mode
                    settings.set_strv(KEY,[f'{a}={m}' for a,m in current.items()])
                dd.connect('notify::selected',change)
                item.add_suffix(dd)
                # Compact separate controls below the app title avoid a wide fixed row.
                expander=Adw.ExpanderRow(title=name,subtitle=raw)
                expander.add_row(item)
                for setting,caption,values,labels in ((STYLE_KEY,'动画样式',STYLES,STYLE_LABELS),(DURATION_KEY,'动画时长',DURATIONS,DURATION_LABELS)):
                    if not settings.props.settings_schema.has_key(setting):continue
                    current=appearance[setting].get(key,'default')
                    choices=list(values);names=list(labels)
                    if current not in choices:choices.append(current);names.append(current+' ms')
                    choice=Adw.ComboRow(title=caption,model=Gtk.StringList.new(names))
                    choice.set_selected(choices.index(current))
                    def select(w,_,k=key,s=setting,opts=choices):
                        if not rebuilding and w.get_selected()<len(opts):write_appearance(settings,s,k,opts[w.get_selected()])
                    choice.connect('notify::selected',select)
                    expander.add_row(choice)
                listing.append(expander)
        finally:rebuilding=False
    search.connect('search-changed',rebuild)
    for k in (KEY,STYLE_KEY,DURATION_KEY):
        if settings.props.settings_schema.has_key(k):settings.connect('changed::'+k,rebuild)
    rebuild()
    return group
