import {DownloadPresentation} from '../extension/island/bridge/presentation.js';
function ok(v,m){if(!v)throw Error(m);}
let now=0,serial=0,changes=0;const timers=new Map();
const view=new DownloadPresentation({clock:()=>now,schedule:(ms,cb)=>{timers.set(++serial,{at:now+ms,cb});return serial;},cancel:id=>timers.delete(id),changed:()=>changes++});
const r={adapterId:'browser.chrome',viewId:'bridge:1',type:'download',state:'running',title:'PRIVATE',progress:{done:5,total:10,ratePerSec:2,rateSource:'sample',etaMs:2500,etaSource:'derived'}};
view.update('s:1',r);ok(changes===0&&view.cards().length===0&&timers.size===0,'default off');
view.configure(['browser.chrome']);let c=view.cards()[0];
ok(c.progress===.5&&c.subtitle.includes('50%')&&c.subtitle.includes('估算剩余')&&c.title==='浏览器下载'&&c.actions.length===0,'read-only projected');
ok(view.cards({sharing:true}).length===0&&view.cards({locked:true}).length===0,'private');
view.update('s:1',{...r,progress:{done:10,total:10}});c=view.cards()[0];
ok(c.subtitle.includes('正在处理'),'not complete by bytes');
view.update('s:1',{...r,state:'paused',progress:{done:5,total:null,ratePerSec:2,rateSource:'sample',etaMs:1,etaSource:'derived'}});c=view.cards()[0];
ok(c.progress===undefined&&c.subtitle.includes('总量未知')&&!c.subtitle.includes('/s'),'unknown/paused');
view.end('s:1',{...r,state:'completed'});ok(view.cards()[0].subtitle.includes('下载完成')&&timers.size===1,'terminal');
view.invalidate(k=>k.startsWith('s:'),true);ok(view.cards().length===1,'graceful close');
now=12001;for(const [id,t] of [...timers])if(t.at<=now){timers.delete(id);t.cb();}
ok(view.cards().length===0&&timers.size===0,'expiry');
view.end('s:2',{...r,viewId:'bridge:2',state:'failed'});view.clearTerminal();ok(timers.size===0&&view.cards().length===0,'revoke');
view.update('s:3',r);view.invalidate(k=>k==='s:3');ok(view.cards().length===0,'disconnect');
view.configure([]);view.end('s:4',r);ok(timers.size===0,'off no terminal timer');
view.destroy();ok(timers.size===0,'destroy');
print('LB_PRESENTATION_OK');
