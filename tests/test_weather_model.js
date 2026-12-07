import {normalizeNmc,normalizeMeteo,solarPhase,nmcQuery,selectNmcStation,weatherNumber,forecastMode,weatherEdge} from '../extension/island/weatherModel.js';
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
