import {isBridgePrivateKey,normalizeBridgePreferences,readBridgePreferences} from '../extension/island/bridge/preferences.js';
function ok(v){if(!v)throw Error('preference contract');}
ok(isBridgePrivateKey('island-bridge-enabled')&&!isBridgePrivateKey('island-enable-downloads'));
ok(!readBridgePreferences({settings_schema:{has_key:()=>false},get_boolean:()=>{throw Error('old schema');}}).enabled);
let calls=0;
ok(!readBridgePreferences({settings_schema:{has_key:()=>true},get_boolean:()=>{calls++;return false;}}).enabled&&calls===1);
ok(normalizeBridgePreferences('{}').v===1);
ok(normalizeBridgePreferences('{"v":2,"apps":{}}')===null);
ok(normalizeBridgePreferences('{"v":1,"apps":{"browser.chrome":{"token":"x"}}}')===null);
const s={settings_schema:{has_key:()=>true},get_boolean:()=>true,get_strv:()=>['browser.chrome','browser.chrome'],get_string:k=>k.endsWith('power')?'eco':'{"v":1,"apps":{"browser.chrome":{"visible":true}}}'};
ok(readBridgePreferences(s).adapters.length===1);
ok(!readBridgePreferences({...s,get_strv:()=>['unknown']}).enabled);
print('LB_PREFERENCES_OK');
