// Pure normalization helpers: never turn missing data into zero.
export function weatherNumber(x) {
    if (x === null || x === undefined || String(x).trim() === '') return null;
    const n = Number(x);
    return Number.isFinite(n) && Math.abs(n) < 9999 ? n : null;
}
const str = x => typeof x === 'string' && x.trim() && !/^(?:[-—–]+|9999(?:\.0+)?|null|undefined|N\/A|暂无|未知)$/i.test(x.trim()) ? x.trim() : '';
const nmcConditions = {0:'晴',1:'多云',2:'阴',3:'阵雨',4:'雷阵雨',5:'雷阵雨伴冰雹',6:'雨夹雪',7:'小雨',8:'中雨',9:'大雨',10:'暴雨',11:'大暴雨',12:'特大暴雨',13:'阵雪',14:'小雪',15:'中雪',16:'大雪',17:'暴雪',18:'雾',19:'冻雨',20:'沙尘暴',21:'小到中雨',22:'中到大雨',23:'大到暴雨',24:'暴雨到大暴雨',25:'大暴雨到特大暴雨',26:'小到中雪',27:'中到大雪',28:'大到暴雪',29:'浮尘',30:'扬沙',31:'强沙尘暴',53:'霾'};
export function nmcCondition(weather) {
    const info = str(weather?.info);
    if (info) return info;
    const code = weatherNumber(weather?.img);
    return code===null ? '' : nmcConditions[code] || '';
}
export function weatherDisplayCondition(w) {
    return str(w?.description)||'实况未报';
}
export function normalizeNmcAir(raw) {
    const a=raw?.data?.air||raw?.data||raw?.air||raw;
    const value=weatherNumber(a?.aqi);
    if(value===null||value<0||value>500)return null;
    const category=value<=50?'优':value<=100?'良':value<=150?'轻度污染':value<=200?'中度污染':value<=300?'重度污染':'严重污染';
    return {aqi:value,airQuality:str(a.text)||category,aqiSource:'中央气象台',aqiObservedAt:str(a.forecasttime)};
}
// Only allow official same-station forecast paths; never fetch arbitrary URLs.
export function nmcForecastPage(url) {
    const s=String(url||'').trim();
    const match=s.match(/^(?:https:\/\/www\.nmc\.cn)?(\/publish\/forecast\/A[A-Z]{2}\/[a-z0-9_-]+\.html)$/i);
    return match?'https://www.nmc.cn'+match[1]:'';
}
// NMC's static forecast table includes CSS-hidden pressure and cloud values.
// Read the direct cells of each hour3 column inside #hourValues, never the
// unrelated historical chart. No DOM/browser or execution of page scripts.
function nmcAttr(tag, name) {
    const m = tag.match(new RegExp('\\s'+name+'\\s*=\\s*(?:"([^"]*)"|\\x27([^\\x27]*)\\x27|([^\\s>]+))','i'));
    return m ? (m[1] ?? m[2] ?? m[3]) : '';
}
function nmcText(s) {
    return s.replace(/<[^>]+>/g,' ').replace(/&nbsp;|&#160;|&#xA0;/gi,' ')
        .replace(/&deg;|&#176;/gi,'°').replace(/&#8451;|&#x2103;/gi,'℃').replace(/\s+/g,' ').trim();
}
const conditionText = text => Object.values(nmcConditions).includes(text) ? text : '';
function nmcTableRows(html) {
    let root=-1,row=-1,depth=0,cells=null,start=0,hidden=false;
    const rows=[];
    for (const m of html.matchAll(/<\/?div\b[^>]*>/gi)) {
        const tag=m[0], closing=tag[1]==='/';
        if (!closing) {
            depth++;
            if(root<0 && nmcAttr(tag,'id')==='hourValues') {root=depth; continue;}
            if(root<0) continue;
            const cls=nmcAttr(tag,'class').split(/\s+/);
            if(row<0 && cls.includes('hour3')) {row=depth; cells=[];}
            else if(row>=0 && depth===row+1) {
                hidden=cls.includes('hide') || cls.includes('hidden');
                start=m.index+tag.length;
            }
        } else {
            if(row>=0 && depth===row+1 && !hidden) cells.push(html.slice(start,m.index));
            if(row>=0 && depth===row) {
                // Admit only the known schema. Do not shift a field if one is absent.
                if(cells.length===7) {
                    const [time,pic,rain,temp,speed,wind,humidity]=cells;
                    const image=pic.match(/<img\b[^>]*>/i)?.[0]||'';
                    const code=nmcAttr(image,'src').match(/\/assets\/img\/w\/\d+x\d+\/\d+\/(\d+)\.png(?:[?#].*)?$/i)?.[1];
                    const desc=conditionText(nmcAttr(image,'alt'))||conditionText(nmcAttr(image,'title'))||nmcCondition({img:code});
                    rows.push([nmcText(time),desc,...[rain,temp,speed,wind,humidity].map(nmcText)]);
                }
                row=-1;cells=null;
            }
            if(root>=0 && depth===root) return rows;
            depth=Math.max(0,depth-1);
        }
    }
    return root<0?null:[]; // null = older markup; partial table is not usable
}
// Read the same station's explicitly published future slots; never passedchart.
export function parseNmcHourlyPage(html,now=Date.now(),stationName='') {
    if(typeof html!=='string'||html.length>2097152)return [];
    html=html.replace(/<!--[\s\S]*?-->/g,'').replace(/<(script|style|noscript)\b[^>]*>[\s\S]*?<\/\1\s*>/gi,'');
    const title=nmcText(html.match(/<title\b[^>]*>([\s\S]*?)<\/title>/i)?.[1]||'');
    if(stationName && title && ![stationName+'-天气预报',stationName+'天气预报'].includes(title.replace(/\s/g,'')))return [];
    const structured=nmcTableRows(html);
    const tokens=nmcText(html.replace(/<img\b[^>]*>/gi,tag=>' '+(conditionText(nmcAttr(tag,'alt'))||conditionText(nmcAttr(tag,'title')))+' '));
    const anchor=/降水\s*气温\s*风速\s*风向\s*(?:气压\s*)?(?:相对)?湿度/.exec(tokens);
    if(!anchor)return [];
    const before=tokens.slice(0,anchor.index);
    if(stationName && !title && !before.includes(stationName))return [];
    const local=new Date(now+28800000), today=local.toISOString().slice(0,10);
    const current=local.toISOString().slice(0,16),limit=new Date(local.getTime()+86400000).toISOString().slice(0,16);
    const midnight=Date.parse(today+'T00:00:00Z'),DAY=86400000;
    const publication=[...before.matchAll(/发布时间\s*[:：]?\s*(?:(\d{4})[-/年])?(\d{1,2})[-/月](\d{1,2})日?\s+\d{1,2}:\d{2}/g)].at(-1);
    let base=midnight;
    if(publication){
        const [,year,month,date]=publication;
        const candidates=Array.from({length:9},(_,i)=>midnight+(i-7)*DAY).filter(ts=>{
            const d=new Date(ts);return (!year||d.getUTCFullYear()===+year)&&d.getUTCMonth()+1===+month&&d.getUTCDate()===+date;
        });
        if(candidates.length!==1)return [];
        base=candidates[0];
    }else if(stationName)return [];
    let rows=structured;
    if(rows===null){
        // Earlier pages have no named wrapper/hidden fields. Limit this path to
        // the known complete column signatures and stop at the history section.
        const raw=tokens.slice(anchor.index+anchor[0].length).split(/预报曲线|24小时实况/)[0];
        const re=/((?:\d{1,2}日\s*)?\d{2}:\d{2})\s*(?:(晴|多云|阴|雨夹雪|阵雨|雷阵雨|小雨|中雨|大雨|暴雨|小雪|中雪|大雪|雾|霾)\s+)?(无降水|[-—–]+|\d+(?:\.\d+)?\s*mm)\s*(-?\d+(?:\.\d+)?\s*(?:℃|°\s*C))\s*([-—–]+|\d+(?:\.\d+)?\s*m\s*\/\s*s)\s*([^\s%]{1,12})\s*([-—–]+|\d+(?:\.\d+)?\s*%)/g;
        rows=Array.from(raw.matchAll(re),m=>m.slice(1));
    }
    const num=(text,re)=>{const m=text.match(re);return m?weatherNumber(m[1]):null;};
    let day=base,prev=-1;const out=new Map();
    for(const [stampText,description,rain,temp,speed,wind,humidity] of rows){
        const hm=/^(?:(\d{1,2})日\s*)?(\d{2}:\d{2})$/.exec(stampText);
        if(!hm||!clockText(hm[2]))continue;
        const [,explicit,time]=hm;
        const min=Number(time.slice(0,2))*60+Number(time.slice(3));
        if(explicit){
            const candidate=Array.from({length:10},(_,i)=>day+(i-1)*DAY)
                .find(ts=>new Date(ts).getUTCDate()===Number(explicit));
            if(candidate===undefined||candidate<base||candidate>midnight+DAY) {
                if(candidate!==undefined&&candidate>midnight+DAY)break;
                continue;
            }
            day=candidate;
        }else if(prev>=21*60&&min<=6*60)day+=DAY;
        prev=min;
        const stamp=new Date(day).toISOString().slice(0,10)+'T'+time;
        if(stamp>limit)break;
        if(stamp<current||out.has(stamp))continue;
        const value=num(temp,/^(-?\d+(?:\.\d+)?)\s*(?:℃|°\s*C)$/);
        const temperature=value!==null&&value>=-90&&value<=65?value:null;
        const direction=/^(?:无持续风向|静风|[东西南北]{1,3}风|偏[东西南北]风|[-—])$/.test(wind)?str(wind):'';
        const h=num(humidity,/^(\d+(?:\.\d+)?)\s*%$/), p=rain==='无降水'?0:num(rain,/^(\d+(?:\.\d+)?)\s*mm$/);
        const ws=num(speed,/^(\d+(?:\.\d+)?)\s*m\s*\/\s*s$/);
        if(temperature===null && p===null && ws===null && !description && !direction && (h===null||h>100))continue;
        out.set(stamp,{time:stamp,temperature,description:description||'',precipitation:p,windSpeed:ws,
            wind:direction,humidity:h!==null&&h<=100?h:null});
    }
    return [...out.values()].sort((a,b)=>a.time.localeCompare(b.time)).slice(0,24);
}
export function clockText(x) {
    const m = String(x || '').match(/(?:^|[ T])(\d{2}):(\d{2})(?::\d{2})?(?:$|[Z+])/);
    return m && +m[1] < 24 && +m[2] < 60 ? m[1]+':'+m[2] : '';
}
const minute = x => {const s = clockText(x); return s ? +s.slice(0,2)*60 + +s.slice(3) : null;};
export function solarPhase(w, now = Date.now()) {
    if (!w || !Number.isFinite(w.utcOffsetSeconds)) return 'neutral';
    const d = new Date(now + w.utcOffsetSeconds*1000);
    const today = d.toISOString().slice(0,10);
    if (w.solarDate !== today) return 'neutral';
    const rise=minute(w.sunrise),set=minute(w.sunset),m=d.getUTCHours()*60+d.getUTCMinutes();
    if(rise===null||set===null||rise>=set) return 'neutral';
    if(Math.abs(m-rise)<=45) return 'dawn';
    if(Math.abs(m-set)<=45) return 'dusk';
    return m>rise&&m<set?'day':'night';
}
export const solarPalette = {
    dawn:['rgba(177,105,88,0.62)','rgba(77,94,130,0.55)','#FFD0A1','#CCB6E3'],
    day:['rgba(38,104,145,0.58)','rgba(25,65,91,0.56)','#FFE093','#F7BF92'],
    dusk:['rgba(82,66,114,0.56)','rgba(182,93,49,0.62)','#C9BCE6','#FFC08A'],
    night:['rgba(33,62,118,0.64)','rgba(81,56,126,0.56)','#B5CCFA','#C5ADEE'],
    neutral:['rgba(43,74,99,0.4)','rgba(43,74,99,0.4)','#C6D8EB','#C6D8EB'],
};
export function weatherIcon(desc, night=false) {
    if (/雷|thunder/i.test(desc)) return 'weather-storm-symbolic';
    if (/雪|snow|sleet/i.test(desc)) return 'weather-snow-symbolic';
    if (/雨|rain|shower|drizzle/i.test(desc)) return 'weather-showers-symbolic';
    if (/雾|霾|尘|沙|fog|haze|dust/i.test(desc)) return 'weather-fog-symbolic';
    if (/阴|overcast/i.test(desc)) return 'weather-overcast-symbolic';
    if (/云|cloud/i.test(desc)) return night?'weather-few-clouds-night-symbolic':'weather-few-clouds-symbolic';
    if (/晴|clear|sunny/i.test(desc)) return night?'weather-clear-night-symbolic':'weather-clear-symbolic';
    return 'weather-few-clouds-symbolic';
}
export function wmoDescription(c) {
    if(c===0)return '晴';
    if(c===1||c===2)return '多云';
    if(c===3)return '阴';
    if(c===45||c===48)return '雾';
    if(c!==null&&c>=95)return '雷雨';
    if([71,73,75,77,85,86].includes(c))return '雪';
    return c!==null&&c>=51?'降雨':'';
}
export function windDirection(deg) {
    return Number.isFinite(deg)&&deg>=0&&deg<=360?['北','东北','东','东南','南','西南','西','西北'][Math.round(deg/45)%8]+'风':'';
}
export const provinces = [['北京','ABJ'],['天津','ATJ'],['上海','ASH'],['重庆','ACQ'],['河北','AHE'],['山西','ASX'],['内蒙古','ANM'],['辽宁','ALN'],['吉林','AJL'],['黑龙江','AHL'],['江苏','AJS'],['浙江','AZJ'],['安徽','AAH'],['福建','AFJ'],['江西','AJX'],['山东','ASD'],['河南','AHA'],['湖北','AHB'],['湖南','AHN'],['广东','AGD'],['广西','AGX'],['海南','AHI'],['四川','ASC'],['贵州','AGZ'],['云南','AYN'],['西藏','AXZ'],['陕西','ASN'],['甘肃','AGS'],['青海','AQH'],['宁夏','ANX'],['新疆','AXJ'],['香港','AXG'],['澳门','AAM'],['台湾','ATW']];
const clean = x => String(x||'').trim().replace(/(?:特别行政区|自治区|省|市|区|县)$/,'');
export function nmcQuery(city, admin='') {
    const s=String(city||'').trim();
    const page=s.match(/^https:\/\/www\.nmc\.cn\/publish\/forecast\/(A[A-Z]{2})\/([a-z0-9_-]+)\.html$/i);
    if(page)return {province:page[1].toUpperCase(),page:'/publish/forecast/'+page[1].toUpperCase()+'/'+page[2]+'.html',name:''};
    const code=s.match(/^nmc:([a-zA-Z0-9]{3,12})$/);
    if(code)return {code:code[1]};
    const parts=s.split(/[\s,，/]+/).filter(Boolean);
    const prefix=provinces.find(([name])=>s.startsWith(name));
    const region=prefix||provinces.find(([name])=>String(admin).includes(name));
    if(!region)return null;
    let name=parts.length>1?parts[parts.length-1]:s;
    if(prefix&&parts.length===1&&s!==prefix[0])name=s.slice(prefix[0].length).replace(/^(?:省|市|自治区)/,'')||prefix[0];
    return {province:region[1],name:clean(name)};
}
export function selectNmcStation(rows,q) {
    if(!Array.isArray(rows)||!q)return null;
    const exact=rows.filter(r=>r&&/^[a-zA-Z0-9]{3,12}$/.test(r.code||'')&&
        (q.page?r.url===q.page:clean(r.city)===q.name));
    return exact.length===1?exact[0]:null;
}
export function normalizeNmc(raw, queryCity, now=Date.now()) {
    if(raw?.code!=null && ![0,'0'].includes(raw.code))return null;
    const d=raw?.data,r=d?.real,cur=r?.weather;
    // Do not combine an observation with a different district's forecast.
    const predicted=d?.predict?.station;
    const different=predicted&&['code','city','province'].some(k=>
        str(predicted[k])&&str(r?.station?.[k])&&str(predicted[k])!==str(r.station[k]));
    const days=!different&&Array.isArray(d?.predict?.detail)?d.predict.detail:[];
    const rain=weatherNumber(cur?.rain),pressure=weatherNumber(cur?.airpressure);
    const temperatureC=weatherNumber(cur?.temperature);
    if(temperatureC===null||temperatureC < -90||temperatureC > 65||!r?.station||!str(r.station.city))return null;
    const sunrise=clockText(r.sunriseSunset?.sunrise),sunset=clockText(r.sunriseSunset?.sunset);
    const solarDate=String(r.sunriseSunset?.sunrise||'').match(/^\d{4}-\d{2}-\d{2}/)?.[0]||'';
    const condition=nmcCondition(cur);
    const province=str(r.station.province),stationCity=str(r.station.city);
    const city=clean(province)===clean(stationCity)?province:[province,stationCity].filter(Boolean).join(' · ');
    const summary={city,
        stationCity,province,stationCode:str(r.station.code),stationPage:nmcForecastPage(r.station.url),queryCity,source:'中央气象台',temperatureC,
        feelsLikeC:weatherNumber(cur.feelst),humidity:weatherNumber(cur.humidity),description:condition,conditionSource:condition?'中央气象台实况':'',
        windDirection:str(r.wind?.direct),windPower:str(r.wind?.power),windSpeed:weatherNumber(r.wind?.speed),windSpeedUnit:'m/s',
        observedRainMm:rain!==null&&rain>=0?rain:null,pressureHpa:pressure!==null&&pressure>0?pressure:null,
        precipitation:rain>0||/雨|雪/.test(condition),alert:Boolean(str(r.warn?.alert)),
        alertText:str(r.warn?.alert),aqi:null,airQuality:'',...(normalizeNmcAir(d.air)||{}),
        sunrise,sunset,solarDate,utcOffsetSeconds:28800,observedAt:str(r.publish_time),updatedAtMs:now,
        daily:[],hourly:[],dailySource:'中央气象台'};
    summary.iconName=weatherIcon(summary.description,solarPhase(summary,now)==='night');
    const today=new Date(now+28800000).toISOString().slice(0,10);
    summary.daily=days.filter(x=>/^\d{4}-\d{2}-\d{2}$/.test(x.date||'')&&x.date>=today).slice(0,7).map(x=>({
        date:x.date,high:weatherNumber(x.day?.weather?.temperature),low:weatherNumber(x.night?.weather?.temperature),
        description:nmcCondition(x.day?.weather),nightDescription:nmcCondition(x.night?.weather),wind:str(x.day?.wind?.direct),
        windPower:str(x.day?.wind?.power),precipitation:weatherNumber(x.precipitation)}));
    const todayRow=summary.daily.find(x=>x.date===today);
    summary.minTempC=todayRow?.low??null;summary.maxTempC=todayRow?.high??null;
    // If the current observation lacks a condition, show this station's
    // applicable day/night forecast, explicitly labelled as a forecast.
    if(!summary.description){
        const local=new Date(now+28800000), hour=local.getUTCHours();
        const beforeDay=hour<7;
        const date=new Date(local.getTime()-(beforeDay?86400000:0)).toISOString().slice(0,10);
        const period=days.find(x=>x.date===date);
        const desc=nmcCondition((hour>=7&&hour<19?period?.day:period?.night)?.weather);
        if(desc){
            summary.description=desc;
            summary.conditionSource='中央气象台预报';
            summary.iconName=weatherIcon(desc,solarPhase(summary,now)==='night');
        }
    }
    return summary;
}
export function normalizeMeteo(d,location,queryCity,now=Date.now()) {
    const c=d?.current,t=weatherNumber(c?.temperature_2m);
    if(t===null)return null;
    const daily=d.daily||{},h=d.hourly||{},desc=wmoDescription(weatherNumber(c.weather_code));
    // Offsets in seconds exceed the NMC sentinel range; validate separately.
    const utcOffsetSeconds=Number.isFinite(d.utc_offset_seconds)&&Math.abs(d.utc_offset_seconds)<=50400?d.utc_offset_seconds:null;
    const date=daily.time?.[0]||'';
    const local=String(c.time||'').replace(' ','T');
    const start=utcOffsetSeconds===null ? local :
        new Date(now+utcOffsetSeconds*1000).toISOString().slice(0,16);
    const end=utcOffsetSeconds===null ? '' :
        new Date(now+utcOffsetSeconds*1000+86400000).toISOString().slice(0,16);
    return {city:location.city,queryCity,source:'Open-Meteo',temperatureC:t,description:desc,
        iconName:weatherIcon(desc,c.is_day===0),feelsLikeC:weatherNumber(c.apparent_temperature),humidity:weatherNumber(c.relative_humidity_2m),
        windDirection:windDirection(weatherNumber(c.wind_direction_10m)),windSpeed:weatherNumber(c.wind_speed_10m),windSpeedUnit:'m/s',
        minTempC:weatherNumber(daily.temperature_2m_min?.[0]),maxTempC:weatherNumber(daily.temperature_2m_max?.[0]),
        sunrise:clockText(daily.sunrise?.[0]),sunset:clockText(daily.sunset?.[0]),solarDate:date,utcOffsetSeconds,
        precipitation:(weatherNumber(c.precipitation)||0)>0||/雨|雪/.test(desc),alert:false,observedAt:local,updatedAtMs:now,
        dailySource:'Open-Meteo',hourlySource:'Open-Meteo',daily:(daily.time||[]).slice(0,7).map((date,i)=>({date,
            high:weatherNumber(daily.temperature_2m_max?.[i]),low:weatherNumber(daily.temperature_2m_min?.[i]),
            description:wmoDescription(weatherNumber(daily.weather_code?.[i])),wind:windDirection(weatherNumber(daily.wind_direction_10m_dominant?.[i]))})),
        showers:(d.minutely_15?.time||[]).map((time,i)=>({time,
            mm:weatherNumber(d.minutely_15.precipitation?.[i])}))
            .filter(x=>x.time>start&&x.mm!==null&&x.mm>=0&&
                Date.parse(x.time+'Z')-Date.parse(start+'Z')<=7200000).slice(0,8),
        hourly:(h.time||[]).map((time,i)=>({time,temperature:weatherNumber(h.temperature_2m?.[i]),description:wmoDescription(weatherNumber(h.weather_code?.[i])),
            probability:weatherNumber(h.precipitation_probability?.[i]),uv:weatherNumber(h.uv_index?.[i]),
            precipitation:weatherNumber(h.precipitation?.[i]),humidity:weatherNumber(h.relative_humidity_2m?.[i]),
            windSpeed:weatherNumber(h.wind_speed_10m?.[i]),wind:windDirection(weatherNumber(h.wind_direction_10m?.[i]))})).filter(x=>x.time>=local&&x.time>=start&&(!end||x.time<=end)).slice(0,24)};
}
export function forecastMode(mode,w) {
    if(['current','hourly','weekly'].includes(mode))return mode;
    return w?.hourly?.length?'hourly':w?.daily?.length?'weekly':'current';
}
export function weatherEdge(id,w) {
    if(id==='sunrise'||id==='sunset')return clockText(w?.[id])||'--:--';
    if(id==='wind')return [w?.windDirection,w?.windPower|| (Number.isFinite(w?.windSpeed)?w.windSpeed+'m/s':'')].filter(Boolean).join(' ')||'--';
    if(id==='humidity')return Number.isFinite(w?.humidity)?w.humidity+'%':'--';
    if(id==='feels')return Number.isFinite(w?.feelsLikeC)?Math.round(w.feelsLikeC)+'°':'--';
    return '';
}

export function daylightPercent(w, now=Date.now()) {
    if (solarPhase(w,now)==='neutral') return null;
    const d=new Date(now+w.utcOffsetSeconds*1000);
    const start=minute(w.sunrise), end=minute(w.sunset);
    return Math.max(0,Math.min(100,Math.round(100*(d.getUTCHours()*60+d.getUTCMinutes()-start)/(end-start))));
}

export function trendBars(values, zeroBased=false) {
    const valid=values.filter(Number.isFinite);
    if (!valid.length) return '';
    const low=zeroBased?0:Math.min(...valid), range=Math.max(...valid)-low;
    return values.map(v=>Number.isFinite(v)?'▁▂▃▄▅▆▇█'[range?Math.round(7*(v-low)/range):(zeroBased?0:3)]:'·').join('');
}

export function rideWindow(w, now=Date.now()) {
    if (!Number.isFinite(w?.utcOffsetSeconds)) return [];
    const local=now+w.utcOffsetSeconds*1000;
    return (w.hourly||[]).filter(item=>{
        const delta=Date.parse(item.time+'Z')-local;
        return delta>0 && delta<=7200000;
    }).slice(0,2);
}

export function isDeviceLocationQuery(city = '') {
    return String(city || '').trim().toLowerCase() === 'auto:device';
}

export function parseStaticGeolocation(text = '') {
    if (typeof text !== 'string' || !text.trim())
        return null;
    const nums = [];
    for (const rawLine of text.split(/\r?\n/)) {
        const line = rawLine.split('#')[0].trim();
        if (!line)
            continue;
        const val = Number(line);
        if (!Number.isFinite(val))
            return null;
        nums.push(val);
        if (nums.length === 2)
            break;
    }
    if (nums.length < 2)
        return null;
    const [lat, lon] = nums;
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180)
        return null;
    return {lat, lon};
}

export function parseReverseGeocode(raw, lat, lon) {
    if (!raw || typeof raw !== 'object')
        return null;
    const addr = raw.address || {};
    const country = String(addr.country_code || '').toUpperCase();
    const province = str(addr.state || addr.province || addr.region || '');
    const municipality = str(addr.city || addr.town || addr.municipality || '');
    const district = str(addr.city_district || addr.district || addr.county || addr.suburb || '');
    const locality = district || municipality || str(addr.village || raw.name || '');
    let display = '';
    if (province && municipality && clean(province) !== clean(municipality))
        display = [province, municipality].join(' · ');
    else
        display = [municipality || province, district && clean(district) !== clean(municipality || province) ? district : ''].filter(Boolean).join(' · ');
    if (!display)
        display = str(raw.name) || `${Number(lat).toFixed(2)},${Number(lon).toFixed(2)}`;
    return {
        lat: Number(lat),
        lon: Number(lon),
        city: display,
        municipality: municipality || province,
        district: locality,
        province,
        country,
        admin: province,
    };
}

// Providers store forecast times as wall-clock ISO strings plus a fixed offset.
// Parse the wall-clock as a UTC-shaped value for drawing only, so the host
// timezone cannot move ticks or change the size of gaps.
const FORECAST_HOUR = 3600000;
function weatherSlotTime(time) {
    if (typeof time!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(time))return NaN;
    const ms=Date.parse(time+'Z');
    return Number.isFinite(ms)&&new Date(ms).toISOString().slice(0,16)===time?ms:NaN;
}
export function futureWeatherSlots(summary, now=Date.now()) {
    const offset=summary?.utcOffsetSeconds;
    if(!Number.isFinite(offset))return [];
    const from=Math.floor((now+offset*1000)/60000)*60000, to=from+24*FORECAST_HOUR;
    const records=new Map();
    for(const row of summary.hourly||[]) {
        const ts=weatherSlotTime(row?.time);
        if(ts>=from&&ts<=to&&!records.has(ts))records.set(ts,row);
    }
    return [...records].sort(([a],[b])=>a-b).map(([,row])=>row).slice(0,24);
}
export function weatherChart(summary, metric, now=Date.now()) {
    if(!['temperature','precipitation'].includes(metric)||!Number.isFinite(summary?.utcOffsetSeconds))return null;
    const rows=futureWeatherSlots(summary,now);
    const rain=metric==='precipitation';
    const samples=rows.map(row=>{
        const value=row[metric], at=weatherSlotTime(row.time);
        return {at,value:Number.isFinite(value)&&(!rain||value>=0)?value:null};
    });
    const known=samples.filter(p=>p.value!==null);
    if(!known.length)return null;
    const intervalHours=summary.hourlySource==='中央气象台 · 3小时'?3:1;
    const interval=intervalHours*FORECAST_HOUR;
    const from=Math.floor((now+summary.utcOffsetSeconds*1000)/60000)*60000, to=from+24*FORECAST_HOUR;
    const series=[];
    for(const sample of samples) {
        if(sample.value===null)continue;
        let tail=series.at(-1);
        if(!tail||sample.at-tail.at(-1).at!==interval)series.push(tail=[]);
        tail.push(sample);
    }
    const values=known.map(p=>p.value);
    let low=rain?0:Math.floor(Math.min(...values)),high=Math.ceil(Math.max(...values));
    if(high-low<3 && !rain){low-=1;high+=1;}
    if(rain&&high<1)high=1;
    return {from,to,low,high,intervalHours,known,series,
        missing:samples.filter(p=>p.value===null).length+Math.max(0,Math.floor((samples.at(-1).at-samples[0].at)/interval)+1-samples.length)};
}
export function weatherTrend(summary, now=Date.now()) {
    const temperature=weatherChart(summary,'temperature',now);
    const rain=weatherChart(summary,'precipitation',now);
    if(!temperature&&!rain)return null;
    // Keep all markers off the plot bottom for temperatures. That baseline
    // belongs to the rain axis; a genuine zero rain still draws a baseline dot.
    if(temperature)temperature.low-=.5;
    if(rain)rain.hasZero=rain.known.some(p=>p.value===0);
    const {from,to}=temperature??rain;
    return {from,to,temperature,rain};
}
export function retainNmcHourly(summary, previous, now=Date.now()) {
    if(summary.hourly.length||!summary.stationCode||previous?.stationCode!==summary.stationCode||
        previous.queryCity!==summary.queryCity||previous.source!=='中央气象台')return;
    const hourly=futureWeatherSlots(previous,now);
    if(!hourly.length)return;
    Object.assign(summary,{hourly,hourlySource:previous.hourlySource,hourlyCached:true,
        hourlyFetchedAtMs:previous.hourlyFetchedAtMs??previous.updatedAtMs,
        hourlyDiagnostic:'NMC_SAME_STATION_CACHE'});
}
