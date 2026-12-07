import {normalizeNmc,normalizeMeteo,solarPhase,nmcQuery,selectNmcStation,weatherNumber,forecastMode,weatherEdge,nmcCondition,weatherIcon,weatherDisplayCondition} from '../extension/island/weatherModel.js';
function assert(x,msg){if(!x)throw Error(msg);}
const now=Date.parse('2026-12-07T00:00:00Z');
const q=nmcQuery('上海 闵行区');
assert(q.province==='ASH'&&q.name==='闵行','district');
assert(nmcQuery('https://www.nmc.cn/publish/forecast/ASH/zuoxing.html').page.endsWith('/zuoxing.html'),'direct NMC page');
assert(!selectNmcStation([{code:'abc',city:'闵行'},{code:'def',city:'闵行'}],q),'ambiguous rejected');
const raw={data:{real:{station:{city:'闵行',province:'上海市'},weather:{temperature:20,info:'晴',humidity:9999,feelst:18},wind:{direct:'北风',power:'微风',speed:2},sunriseSunset:{sunrise:'2026-12-07 06:42',sunset:'2026-12-07 17:08'}},predict:{detail:[{date:'2026-12-07',day:{weather:{temperature:'24',info:'阴'}},night:{weather:{temperature:'12',info:'小雨'}}}]}}};
const s=normalizeNmc(raw,'上海 闵行',now);
assert(s.temperatureC===20&&s.humidity===null&&s.daily[0].high===24&&s.daily[0].nightDescription==='小雨','NMC normalize');
assert(solarPhase(s,Date.parse('2026-12-06T22:40:00Z'))==='dawn','city dawn');
assert(solarPhase(s,Date.parse('2026-12-07T09:08:00Z'))==='dusk','city dusk');
assert(solarPhase(s,Date.parse('2026-12-07T14:00:00Z'))==='night','city night');
assert(solarPhase(s,now+86400000)==='neutral','stale solar date');
assert(weatherNumber('9999')===null&&weatherNumber('0')===0,'missing');
assert(forecastMode('auto',s)==='weekly'&&weatherEdge('sunrise',s)==='06:42','fallback');
const o=normalizeMeteo({utc_offset_seconds:32400,current:{temperature_2m:10,time:'2026-12-07T10:00',weather_code:0},daily:{time:['2026-12-07'],sunrise:['2026-12-07T06:30'],sunset:['2026-12-07T16:30']},hourly:{time:['2026-12-07T09:00','2026-12-07T10:00'],temperature_2m:[9,10]}},{city:'Tokyo'},'Tokyo',now);
assert(o.hourly.length===1&&o.utcOffsetSeconds===32400&&o.sunrise==='06:30','hourly future only');
print('WEATHER_MODEL_OK');

assert(nmcCondition({info:'-',img:'0'})==='晴','missing text uses code zero');
assert(nmcCondition({info:'9999',img:'2'})==='阴','sentinel uses code');
assert(nmcCondition({info:'小雨',img:0})==='小雨','valid text has priority');
assert(nmcCondition({info:'-',img:'9999'})==='','no fabricated condition');
assert(weatherIcon('')!=='weather-severe-alert-symbolic','missing is not alert');
assert(weatherDisplayCondition({description:'-'})==='实况未报','missing label');
const missing=JSON.parse(JSON.stringify(raw));
missing.data.real.weather.info='-';missing.data.real.weather.img='1';missing.data.real.warn={alert:'-'};
assert(normalizeNmc(missing,'上海 闵行',now).description==='多云'&&!normalizeNmc(missing,'上海 闵行',now).alert,'code and false warning');
assert(nmcQuery('nmc:Ab123').code==='Ab123','explicit station');

missing.data.real.weather.img='9999';
const forecast=normalizeNmc(missing,'上海 闵行',now);
assert(forecast.description==='阴'&&forecast.conditionSource==='中央气象台预报','same station forecast fallback');
assert(weatherDisplayCondition(forecast)==='阴（预报）'&&!forecast.precipitation,'forecast labelled, not observation');
missing.data.predict.detail=[];
const unknown=normalizeNmc(missing,'上海 闵行',now);
assert(!unknown.description&&weatherDisplayCondition(unknown)==='实况未报','no invented fallback');
