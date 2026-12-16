import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {GrantSource} from '../extension/island/bridge/grantSource.js';
const [helper,root,profile]=ARGV;
const loop=new GLib.MainLoop(null,false);
let source=null,stage=0,failed=false,deadline=0;
function fail(msg){failed=true;printerr(msg);loop.quit();}
function check(v,msg){if(!v)throw Error(msg);}
function changed(){
    // Avoid synchronous re-entrance from cache.configure().
    GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE,()=>{
        if(!source||failed)return GLib.SOURCE_REMOVE;
        try{
            const g=source.get('browser.chrome',profile),s=source.status();
            if(stage===0&&g){
                check(s.monitors===3&&s.child===0,'loaded via private helper');
                stage=1;
                // Replace the parent directory inode; old root watch is stale.
                const parent=Gio.File.new_for_path(root).get_parent();
                parent.move(parent.get_parent().get_child('bridge-grants-old'),Gio.FileCopyFlags.NONE,null,null);
            }else if(stage===1&&!g&&s.state!=='ready'){
                check(s.count===0,'authority revoked after parent replacement');stage=2;
                const parent=Gio.File.new_for_path(root).get_parent();
                parent.get_parent().get_child('bridge-grants-old').move(parent,Gio.FileCopyFlags.NONE,null,null);
            }else if(stage===2&&g&&s.state==='ready'){
                stage=4;
                Gio.File.new_for_path(root+'/'+profile+'.json').delete(null);
            }else if(stage===4&&s.state==='ready'&&!g){
                stage=3;
                source.configure([]);
                const off=source.status();
                check(off.monitors===0&&off.child===0&&off.count===0&&off.pending===0,'disable releases all sources');
                loop.quit();
            }
        }catch(e){fail(e.message);}
        return GLib.SOURCE_REMOVE;
    });
}
source=new GrantSource({helper,root,onChanged:changed});
check(source.status().monitors===0&&source.status().child===0,'disabled no resources');
source.configure(['browser.chrome']);
deadline=GLib.timeout_add(GLib.PRIORITY_DEFAULT,6000,()=>{deadline=0;fail('grant source timeout');return GLib.SOURCE_REMOVE;});
loop.run();
if(deadline)GLib.Source.remove(deadline);
source.destroy();
if(failed||stage!==3)throw Error('grant source regression');
print('LB_GRANT_SOURCE_OK');
