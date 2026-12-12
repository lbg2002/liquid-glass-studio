import contextlib,io,json,runpy,unittest
from pathlib import Path
from unittest.mock import Mock,patch
M=runpy.run_path(str(Path(__file__).resolve().parents[1]/'bin'/'liquid-ctl'))
class AgentTests(unittest.TestCase):
    def test_multiselect_and_form(self):
        main=M['main']
        for mode in ('multi','form'):
            call=Mock(return_value={'ok':True,'id':'test:id'})
            with patch.dict(main.__globals__,{'agent_call':call}),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['ask',mode,'--app','test','--title','Demo','--option','a:One','--option','b:Two','--no-wait']),0)
            self.assertEqual(call.call_args.args[0]['payload']['interaction']['type'],mode)

    def test_managed_create_update(self):
        main=M['main'];call=Mock(return_value={'ok':True,'id':'xiaote:task'})
        with patch.dict(main.__globals__,{'agent_call':call}),contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['activity','create','xiaote:task','--title','工作','--progress','0.2']),0)
        req=call.call_args.args[0];self.assertEqual(req['payload']['progress'],.2)
        token=json.loads(out.getvalue())['token'];self.assertEqual(len(token),64)
        with patch.dict(main.__globals__,{'agent_call':call}),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(['activity','update','xiaote:task','--token',token,'--progress','.8']),0)
        self.assertEqual(call.call_args.args[0]['payload'],{'progress':.8})
    def test_config_atomic(self):
        settings,schema,GLib=M['load_settings']()
        apply=M['apply_settings'];old=settings.get_string('island-idle-style')
        with self.assertRaises(ValueError):apply(settings,schema,GLib,{'island-idle-style':'weather','island-whale-period-sec':999})
        self.assertEqual(settings.get_string('island-idle-style'),old)
        with self.assertRaises(ValueError):apply(settings,schema,GLib,{'island-enable-dbus-api':False})
        with self.assertRaises(ValueError):apply(settings,schema,GLib,{'island-idle-style':'arbitrary'})
        self.assertTrue(apply(settings,schema,GLib,{'island-idle-style':'weather'},dry_run=True)['dryRun'])
        self.assertEqual(settings.get_string('island-idle-style'),old)
        self.assertTrue(apply(settings,schema,GLib,{'island-idle-style':'signature','island-signature-text':'Hello'})['ok'])
        self.assertEqual(settings.get_string('island-idle-style'),'signature')
    def test_theme_presets(self):
        settings,schema,GLib=M['load_settings']()
        presets=M['read_json_file'](M['ROOT']/'shared'/'presets.json')['presets']
        for p in presets:
            updates={**p['values'],'preset':p['id']}
            self.assertTrue(M['apply_settings'](settings,schema,GLib,updates,set(updates),True)['dryRun'])
    def test_runtime(self):
        main=M['main'];call=Mock(return_value={'ok':True,'weather':{'city':'闵行','hourly':[]}})
        with patch.dict(main.__globals__,{'runtime_call':call}),contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(['weather','hourly']),0)
        self.assertFalse(json.loads(out.getvalue())['available'])
        call.assert_called_once_with('weather-get')
if __name__=='__main__':unittest.main()
