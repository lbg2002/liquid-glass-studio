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
assert(weatherDisplayCondition(forecast)==='阴'&&!forecast.precipitation,'forecast labelled, not observation');
missing.data.predict.detail=[];
const unknown=normalizeNmc(missing,'上海 闵行',now);
assert(!unknown.description&&weatherDisplayCondition(unknown)==='实况未报','no invented fallback');

import {parseNmcHourlyPage,nmcForecastPage,normalizeNmcAir} from '../extension/island/weatherModel.js';
const html='<div>降水</div><div>气温</div><div>风速</div><div>风向</div><div>湿度</div>'+
'<div>14:00</div><img alt="阴"><div>-</div><div>24.5℃</div><div>3.3m/s</div><div>西北风</div><div>82.4%</div>'+
'<div>17:00</div><img alt="小雨"><div>0.2mm</div><div>21.3℃</div><div>2.2m/s</div><div>北风</div><div>81%</div>'+
'<div>08日02:00</div><img alt="小雨"><div>0.3mm</div><div>15.9℃</div><div>3.2m/s</div><div>北风</div><div>84.4%</div>';
const hourly=parseNmcHourlyPage(html,Date.parse('2026-12-07T07:00:00Z'));
assert(hourly.length===2&&hourly[0].time==='2026-12-07T17:00'&&hourly[1].time==='2026-12-08T02:00','future slots across midnight');
assert(hourly[0].temperature===21.3&&hourly[0].precipitation===0.2&&hourly[1].humidity===84.4,'units');
assert(parseNmcHourlyPage('<div>历史观测 14:00 - 20℃ 1m/s 北风 50%</div>',now).length===0,'reject history');
assert(nmcForecastPage('/publish/forecast/ASH/zuoxing.html')==='https://www.nmc.cn/publish/forecast/ASH/zuoxing.html','official path');
assert(nmcForecastPage('https://evil.example/publish/forecast/ASH/zuoxing.html')==='','reject arbitrary URL');
assert(normalizeNmcAir({aqi:'51',text:'良'}).aqi===51,'direct AQI');
assert(normalizeNmcAir({data:{aqi:9999}})===null,'missing AQI');
assert(forecastMode('hourly',s)==='hourly','explicit hourly opens even if missing');
print('WEATHER_HOURLY_AIR_OK');

const row=(time,temp,rain='-')=>'<div>'+time+'</div><img title="小雨"><div>'+rain+'</div><div>'+temp+'℃</div><div>2.3m/s</div><div>北风</div><div>81%</div>';
// Published NMC desktop layout observed 2026-12-04: publication dates precede today,
// repeated 11:00/14:00 blocks and explicit day boundaries.
const multi='<div>闵行</div>发布时间：12-04 12:00<div>降水 气温 风速 风向 湿度</div>'+
 row('17:00',20)+row('23:00',16)+row('05日02:00',16)+row('11:00',23)+row('14:00',26)+row('11:00',23)+row('14:00',26)+row('23:00',20)+
 row('06日02:00',20)+row('23:00',18)+row('07日02:00',16)+row('17:00',14)+row('20:00',13)+row('23:00',12,'无降水')+
 row('08日02:00',12)+row('05:00',11)+row('08:00',11)+row('11:00',13)+row('14:00',14)+row('17:00',13)+row('20:00',12)+row('23:00',10);
const future=parseNmcHourlyPage(multi,Date.parse('2026-12-07T12:31:00Z'),'闵行');
assert(future.length===8&&future[0].time==='2026-12-07T23:00'&&future.at(-1).time==='2026-12-08T20:00','published multi-day overlap');
assert(future[0].precipitation===0&&future[0].description==='小雨','no precipitation and title');
assert(parseNmcHourlyPage(multi,Date.parse('2026-12-15T12:31:00Z'),'闵行').length===0,'stale publication rejected');
assert(parseNmcHourlyPage(multi,Date.parse('2026-12-07T12:31:00Z'),'浦东').length===0,'station mismatch');
assert(parseNmcHourlyPage(html,now,'闵行').length===0,'undated station page rejected');
const cross='<div>闵行 发布时间：12-31 12:00 降水 气温 风速 风向 湿度</div>'+row('23:00',5)+row('01日02:00',4);
assert(parseNmcHourlyPage(cross,Date.parse('2026-12-31T13:00:00Z'),'闵行')[1].time==='2027-01-01T02:00','year boundary');
print('NMC_PUBLISHED_DATE_OK');
import {daylightPercent,trendBars,rideWindow,isDeviceLocationQuery,parseStaticGeolocation,parseReverseGeocode} from '../extension/island/weatherModel.js';
assert(daylightPercent(o,now)===25 && daylightPercent(o,now+86400000)===null,'daylight');
assert(trendBars([0,null,2])==='▁·█' && !trendBars([null]),'sparse');
assert(rideWindow(o,now).length===1 && !rideWindow(o,now+7200000).length,'ride time zone');
assert(trendBars([0,0],true)==='▁▁','no rain');
assert(isDeviceLocationQuery('auto:device') && !isDeviceLocationQuery('') && !isDeviceLocationQuery('auto:ip'),'device query flag');
const staticLoc=parseStaticGeolocation('# static coords\n31.2304\n121.4737 # shanghai\n0.5\n');
assert(staticLoc && Math.abs(staticLoc.lat-31.2304)<1e-6 && Math.abs(staticLoc.lon-121.4737)<1e-6,'static geolocation');
assert(parseStaticGeolocation('95.0\n120.0')===null,'invalid lat rejected');
const revCn=parseReverseGeocode({address:{country_code:'cn',state:'浙江省',city:'杭州市',district:'西湖区'}},30.27,120.15);
assert(revCn.country==='CN' && revCn.city==='浙江省 · 杭州市' && revCn.district==='西湖区','reverse geocode CN');
const revMunicipality=parseReverseGeocode({address:{country_code:'cn',state:'上海市',city:'上海市',city_district:'闵行区'}},31.11,121.38);
assert(revMunicipality.city==='上海市 · 闵行区','reverse geocode municipality');
print('DEVICE_LOCATION_MODEL_OK');

const liveTable=(st, rows, date='12-18 12:00')=>'<title>'+st+'-天气预报</title> 上海市 '+st+' 发布时间：'+date+
    '<div id="hours_title">降水 气温 风速 风向 气压 湿度 云量</div><div id=hourValues><div id=day0>'+rows+'</div></div>';
const liveCol=(time,tc,rain='0.7mm',icon='7',humidity='90.3%')=>'<div class="hour3 hbg"><div>'+time+
    '</div><div class=hourimg><img src="https://image.nmc.cn/assets/img/w/40x40/3/'+icon+'.png"></div>'+
    '<div>'+rain+'</div><div class=tmp_lte_10>'+tc+'℃</div><div>3.3m/s</div><div>东北风</div>'+
    '<div class=hide>1027.7hPa</div><div>'+humidity+'</div><div class="text hide">94.4%</div></div>';
const stamp=Date.parse('2026-12-18T05:20:00Z');
const districtTable=liveTable('闵行',liveCol('11:00',9)+liveCol('14:00',7.3)+liveCol('17:00',8,'-','9999','9999%')+
    liveCol('20:00','9999')+liveCol('23:00',8.4,'无降水')+liveCol('19日02:00',8.4)+liveCol('05:00',8.3));
const district=parseNmcHourlyPage(districtTable,stamp,'闵行');
assert(district.length===6&&district[0].time==='2026-12-18T14:00'&&district[0].temperature===7.3&&
    district[0].wind==='东北风'&&district[0].description==='小雨'&&district[0].humidity===90.3&&
    district[0].precipitation===0.7&&district[0].windSpeed===3.3,'official hour3 visible cells and condition code');
assert(district[1].description===''&&district[1].precipitation===null&&district[1].humidity===null&&
    district[3].precipitation===0&&district[4].time==='2026-12-19T02:00','sentinel, true zero, cross midnight');
assert(!district.some(r=>r.time.endsWith('11:00'))&&district[2].time.endsWith('20:00')&&district[2].temperature===null,'past slots removed; missing temperature preserves other measurements');
assert(!parseNmcHourlyPage(districtTable.replace('闵行-天气预报','徐家汇-天气预报'),stamp,'闵行').length,'district not verified by unrelated text');
assert(!parseNmcHourlyPage(districtTable,stamp+86400000*10,'闵行').length,'reject stale table');
assert(parseNmcHourlyPage(liveTable('闵行',liveCol('23:00',-1)+liveCol('01日02:00',0),'12-31 12:00'),
   Date.parse('2026-12-31T14:00:00Z'),'闵行')[1].time==='2027-01-01T02:00','structured year rollover');
assert(!parseNmcHourlyPage(liveTable('闵行','')+'<div>历史</div>'+liveCol('14:00',26),stamp,'闵行').length,'ignore rows outside forecast');
const realSample={code:0,data:{real:{station:{code:'ttcsH',city:'闵行',province:'上海市'},publish_time:'2026-12-18 13:20',
    weather:{temperature:8.5,humidity:93,rain:1.3,airpressure:9999,feelst:7.3,info:'小雨',img:'7'},wind:{direct:'东北风',speed:0.7}},
    predict:{station:{code:'bwUMl',city:'徐家汇'},detail:[{date:'2026-12-18',day:{weather:{temperature:20}}}]},passedchart:[{time:'14:00',temperature:99}]}};
const r=normalizeNmc(realSample,'上海 闵行',stamp);
assert(r.stationCode==='ttcsH'&&r.temperatureC===8.5&&r.description==='小雨'&&r.observedRainMm===1.3&&
    r.pressureHpa===null&&r.observedAt==='2026-12-18 13:20'&&!r.daily.length&&!r.hourly.length,'real source isolated from history and foreign forecast');
realSample.data.real.weather.rain=0; realSample.data.real.weather.airpressure=1018;
assert(normalizeNmc(realSample,'闵行',stamp).observedRainMm===0 && normalizeNmc(realSample,'闵行',stamp).pressureHpa===1018,'observed zero and pressure');
realSample.data.real.weather.rain='9999';
assert(normalizeNmc(realSample,'闵行',stamp).observedRainMm===null,'missing observed rainfall');
print('NMC_LIVE_LAYOUT_OK');

import {futureWeatherSlots,weatherChart,retainNmcHourly} from '../extension/island/weatherModel.js';
const chartWeather={utcOffsetSeconds:28800,hourlySource:'中央气象台 · 3小时',hourly:district,
    source:'中央气象台',queryCity:'上海 闵行',stationCode:'ttcsH',updatedAtMs:stamp};
const temperatures=weatherChart(chartWeather,'temperature',stamp);
const rainBars=weatherChart(chartWeather,'precipitation',stamp);
assert(temperatures.series.length===2&&temperatures.series[0].length===2&&
    temperatures.series[1].length===3&&temperatures.missing===1,'known temperature runs split for missing 20:00');
assert(rainBars.known.some(x=>x.value===0.7)&&rainBars.known.some(x=>x.value===0)&&
    !rainBars.known.some(x=>new Date(x.at).getUTCHours()===17)&&rainBars.missing===1,'missing rainfall is not a zero bar');
const localDist=(temperatures.series[1][1].at-temperatures.series[0][1].at)/3600000;
assert(localDist===9&&new Date(temperatures.series[1][1].at).toISOString().startsWith('2026-12-19T02:00'),
    'time-proportional segments cross midnight in station local time');
const previous={...chartWeather,hourlyFetchedAtMs:stamp};
const after={...chartWeather,hourly:[]};
retainNmcHourly(after,previous,Date.parse('2026-12-18T09:01:00Z'));
assert(after.hourlyCached&&after.hourly.length===4&&after.hourly[0].time==='2026-12-18T20:00'&&after.hourlyFetchedAtMs===stamp,
    'retaining forecast drops elapsed points without freshening cached data');
const other={...chartWeather,stationCode:'bwUMl',hourly:[]};
retainNmcHourly(other,previous,stamp);
assert(!other.hourlyCached&&!other.hourly.length,'no cross-station cache');
const mid={utcOffsetSeconds:32400,hourly:[{time:'2026-12-19T00:00',temperature:4,precipitation:0},
    {time:'2026-12-19T00:00',temperature:99},{time:'2026-12-19T01:00',temperature:null},
    {time:'2026-12-19T02:00',temperature:2},{time:'2026-02-31T11:00',temperature:3}]};
assert(futureWeatherSlots(mid,Date.parse('2026-12-18T14:30:00Z')).length===3&&
    weatherChart(mid,'temperature',Date.parse('2026-12-18T14:30:00Z')).series.length===2,
    'other provider valid hourly times, stable duplicates, missing temperature splits');
print('WEATHER_CHART_MODEL_OK');

import {weatherTrend} from '../extension/island/weatherModel.js';
const combo=weatherTrend(chartWeather,stamp);
assert(combo.from===combo.temperature.from&&combo.from===combo.rain.from&&combo.to===combo.rain.to&&
    combo.rain.hasZero&&combo.temperature.series.length===2&&combo.rain.missing===1,
    'dual axes share time and preserve separate data availability');
const rainMissing={...chartWeather,hourly:chartWeather.hourly.map(x=>({...x,precipitation:null}))};
const missingRainTrend=weatherTrend(rainMissing,stamp);
assert(missingRainTrend.temperature&&!missingRainTrend.rain,'missing rain leaves no fabricated axis or zero');
const noRain={...chartWeather,hourly:chartWeather.hourly.map(x=>({...x,temperature:-5,precipitation:0}))};
const dryTrend=weatherTrend(noRain,stamp);
assert(dryTrend.temperature.high<0&&dryTrend.rain.low===0&&dryTrend.rain.high>0&&
    dryTrend.rain.hasZero&&dryTrend.rain.known.every(x=>x.value===0),'negative temperatures use independent scale from all-zero rain');
const rainOnly={...chartWeather,hourly:chartWeather.hourly.map(x=>({...x,temperature:null}))};
assert(!weatherTrend(rainOnly,stamp).temperature&&weatherTrend(rainOnly,stamp).rain,'keep useful rain-only view');
print('WEATHER_DUAL_AXIS_OK');
