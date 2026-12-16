import {estimatePosition,updateMedia,permits} from '../extension/island/bridge/media.js';
function ok(v,m){if(!v)throw Error(m);}
const rec={owner:':1.8',trackId:'/track/1',positionMs:1000,durationMs:10000,updatedAtMs:1000,playing:true,rate:1};
ok(!permits(rec,'Seek',rec.owner,rec.trackId),'missing capability');
updateMedia(rec,{CanControl:true,CanSeek:true,CanPause:true,Rate:2},[],2000);
ok(rec.positionMs===2000&&estimatePosition(rec,3000)===4000,'rate anchor');
ok(permits(rec,'Seek',rec.owner,rec.trackId)&&!permits(rec,'Seek',':1.9',rec.trackId),'owner');
ok(!permits(rec,'Seek',rec.owner,'/track/0'),'old track');
ok(permits(rec,'PlayPause',rec.owner)&&!permits(rec,'Next',rec.owner),'individual flags');
updateMedia(rec,{PlaybackStatus:'Paused'},['CanSeek'],3000);
ok(rec.positionMs===4000&&!permits(rec,'Seek',rec.owner,rec.trackId)&&!permits(rec,'PlayPause',rec.owner),'pause invalidation');
updateMedia(rec,{Metadata:{'mpris:trackid':'/track/2','xesam:title':'Next','xesam:album':'Album','mpris:length':10000000}},[],4000);
ok(rec.positionMs===0&&rec.album==='Album','new track');
updateMedia(rec,{},['Metadata','CanControl'],5000);
ok(!rec.title&&!rec.canControl,'clear invalidated');
print('LB_MPRIS_OK');
