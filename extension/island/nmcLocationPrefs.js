import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk';
import {provinces} from './weatherModel.js';

export function addNmcLocationRows(group, settings, cityEntry) {
    const province=new Adw.ComboRow({title:'国内省份 / 直辖市',model:Gtk.StringList.new(provinces.map(p=>p[0]))});
    const district=new Adw.ComboRow({title:'城市 / 区县（中央气象台站点）',model:Gtk.StringList.new(['请先加载站点']),sensitive:false});
    const action=new Adw.ActionRow({title:'选择精确气象站点',subtitle:'按省加载，选中区县后应用'});
    const load=new Gtk.Button({label:'加载区县',valign:Gtk.Align.CENTER});
    const apply=new Gtk.Button({label:'应用站点',valign:Gtk.Align.CENTER,sensitive:false});
    action.add_suffix(load);action.add_suffix(apply);
    group.add(province);group.add(district);group.add(action);
    let rows=[],serial=0,process=null;
    const cache=new Map();
    const show=(items,region)=>{
        rows=items;
        const counts=new Map();
        for(const item of rows)counts.set(item.city,(counts.get(item.city)||0)+1);
        district.model=Gtk.StringList.new(rows.map(r=>counts.get(r.city)>1?r.city+'（'+r.code+'）':r.city));
        district.selected=Math.max(0,rows.findIndex(r=>'nmc:'+r.code===settings.get_string('island-weather-city')));
        district.sensitive=apply.sensitive=rows.length>0;
        action.subtitle=region+' · '+rows.length+' 个站点';
    };
    const reset=()=>{
        serial++;
        if(process){try{process.force_exit();}catch(_e){} process=null;}
        rows=[];district.model=Gtk.StringList.new(['请先加载站点']);
        district.sensitive=apply.sensitive=false;load.sensitive=true;
        action.subtitle='按省加载，选中区县后应用';
    };
    province.connect('notify::selected',()=>{
        reset();const p=provinces[province.selected];
        if(p&&cache.has(p[1]))show(cache.get(p[1]),p[0]);
    });
    load.connect('clicked',()=>{
        const p=provinces[province.selected];if(!p)return;
        if(cache.has(p[1])){show(cache.get(p[1]),p[0]);return;}
        reset();const token=serial;
        load.sensitive=false;action.subtitle='正在加载区县…';
        try{
            const child=Gio.Subprocess.new(['curl','-fsSL','--connect-timeout','4','--max-time','10','--max-filesize','2097152','--user-agent','Mozilla/5.0 LiquidShell/2.2','--','https://www.nmc.cn/rest/province/'+p[1]],Gio.SubprocessFlags.STDOUT_PIPE|Gio.SubprocessFlags.STDERR_SILENCE);
            process=child;
            child.communicate_utf8_async(null,null,(source,result)=>{
                if(token!==serial)return;
                process=null;load.sensitive=true;
                try{
                    const [ok,out]=source.communicate_utf8_finish(result);
                    if(!ok||!source.get_successful())throw Error('request failed');
                    const raw=JSON.parse(out),seen=new Set();
                    const items=(Array.isArray(raw)?raw:[]).filter(r=>r&&typeof r.code==='string'&&/^[A-Za-z0-9]{3,12}$/.test(r.code)&&typeof r.city==='string'&&r.city.trim()&&!seen.has(r.code)&&seen.add(r.code)).map(r=>({code:r.code,city:r.city.trim().slice(0,60)})).sort((a,b)=>a.city.localeCompare(b.city,'zh'));
                    if(!items.length)throw Error('empty');
                    cache.set(p[1],items);show(items,p[0]);
                }catch(_e){action.subtitle='站点加载失败，请检查网络后重试';}
            });
        }catch(_e){load.sensitive=true;action.subtitle='无法启动天气请求，请检查 curl';}
    });
    apply.connect('clicked',()=>{
        const r=rows[district.selected];if(!r)return;
        if(!['auto','nmc'].includes(settings.get_string('island-weather-source')))settings.set_string('island-weather-source','auto');
        settings.set_string('island-weather-city','nmc:'+r.code);
        cityEntry.text='nmc:'+r.code;
        action.subtitle='已应用：'+r.city;
    });
}
