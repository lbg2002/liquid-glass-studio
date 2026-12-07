import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import {DbusActivityProvider} from '../extension/island/providers/dbusActivityProvider.js';
const p=new DbusActivityProvider(()=>{});
const loop=new GLib.MainLoop(null,false);
p.start();
GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT,30,()=>{loop.quit();return GLib.SOURCE_REMOVE;});
loop.run();p.destroy();
