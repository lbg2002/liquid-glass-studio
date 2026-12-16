import {systemTaskProgress,systemTaskTerminal,NotificationActions} from '../extension/island/bridge/systemTaskModel.js';
function ok(v,m){if(!v)throw Error(m);}
const p={Uid:1000,Sender:':1.2',Role:1,Percentage:101};
ok(systemTaskProgress(p,1000).progress===undefined,'unknown percentage');
ok(systemTaskProgress({...p,Percentage:100},1000).progress===1,'100 not terminal');
ok(!systemTaskProgress(p,1001),'foreign user');
ok(!systemTaskProgress({...p,Sender:''},1000),'unknown sender');
ok(!systemTaskProgress({...p,Role:0},1000),'unknown role');
ok(systemTaskTerminal(1,false)==='软件事务完成'&&systemTaskTerminal(1,true)!=='软件事务完成','explicit success only');
const a={label:'Open',activate(){}},b={label:'Delete',activate(){}},tokens=new NotificationActions();
const [first]=tokens.update([a,b]);
tokens.update([b]);ok(tokens.take(first.id,[b])===null,'removed action cannot retarget');
const [second]=tokens.update([a]);
ok(tokens.take(second.id,[a])===a&&tokens.take(second.id,[a])===null,'consume once');
print('LB_SYSTEM_OK');
