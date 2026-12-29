"""Actual local Git switches in temporary repositories, no network or live GNOME."""
import json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'sdk'))
from liquid_island.maintenance import Maintenance,version,UUID,REPO
from liquid_island.policy import GrantStore,PolicyError,component_lock
class Fixture(Maintenance):
    def require_quiet(self):pass
    def fetch(self,tag):return self.git('rev-parse','refs/tags/'+tag+'^{commit}')
class TestMaintenance(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'repo';self.root.mkdir()
        self.store=GrantStore(Path(self.tmp.name)/'grants')
        self.git('init','-b','main')
        self.git('config','user.name','QA');self.git('config','user.email','qa@example.invalid')
        self.git('remote','add','origin',REPO)
        (self.root/'extension/schemas').mkdir(parents=True)
        (self.root/'.gitignore').write_text('extension/schemas/gschemas.compiled\n')
        (self.root/'extension/schemas/test.gschema.xml').write_text('<schemalist><schema id="io.example.Test" path="/io/example/test/"><key name="flag" type="b"><default>false</default></key></schema></schemalist>')
        self.commit('2.9.3-rc.1');self.old=self.git('rev-parse','HEAD')
        self.commit('3.0.0');self.new=self.git('rev-parse','HEAD');self.git('tag','v3.0.0')
        self.git('switch','--detach',self.old)
        self.m=Fixture(self.root,self.store,release=lambda:'v3.0.0')
    def git(self,*args):
        return subprocess.check_output(['git',*args],cwd=self.root,text=True,stderr=subprocess.DEVNULL).strip()
    def commit(self,v):
        (self.root/'extension/metadata.json').write_text(json.dumps({'uuid':UUID,'version-name':v}))
        self.git('add','.');self.git('commit','-m',v)
    def test_update_and_rollback(self):
        self.assertTrue(self.m.check()['available'])
        state=self.m.stage('v3.0.0')
        self.assertEqual(state['target'],self.new)
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.m.apply()['phase'],'applied')
        self.assertEqual(self.git('rev-parse','HEAD'),self.new)
        self.assertTrue((self.root/'extension/schemas/gschemas.compiled').exists())
        self.assertEqual(self.m.rollback()['phase'],'staged')
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.git('rev-parse','main'),self.new)
    def test_runtime_lease_excludes_update_and_new_components(self):
        self.m.stage()
        with component_lock(self.store):
            with component_lock(self.store):pass
            with self.assertRaises(PolicyError):self.m.apply()
            self.assertEqual(self.git('rev-parse','HEAD'),self.old)
            self.assertEqual(self.m.status()['state']['phase'],'staged')
        original=self.m.switch
        def switch(sha):
            with self.assertRaises(PolicyError):
                with component_lock(self.store):pass
            return original(sha)
        with patch.object(self.m,'switch',side_effect=switch):
            self.assertEqual(self.m.apply()['phase'],'applied')
            self.assertEqual(self.m.rollback()['phase'],'staged')
        with component_lock(self.store):pass
    def test_cross_process_runtime_lease(self):
        import os,select
        code=("import sys;from pathlib import Path;from liquid_island.policy import GrantStore,component_lock;"
              "store=GrantStore(Path(sys.argv[1]));"
              "ctx=component_lock(store);ctx.__enter__();print('ready',flush=True);sys.stdin.read(1)")
        env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'sdk'))
        self.m.stage()
        child=subprocess.Popen([sys.executable,'-c',code,str(self.store.root)],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
        try:
            ready,_,_=select.select([child.stdout],[],[],5)
            self.assertTrue(ready,'child did not acquire lease')
            self.assertEqual(child.stdout.readline().strip(),'ready')
            with self.assertRaises(PolicyError):self.m.apply()
            self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        finally:
            child.stdin.close()
            try:child.wait(timeout=5)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=5)
            child.stdout.close();child.stderr.close()
        self.assertEqual(child.returncode,0)
        self.assertEqual(self.m.apply()['phase'],'applied')
    def test_dirty_and_release_change(self):
        with self.assertRaises(PolicyError):self.m.stage('v3.0.1')
        p=self.root/'local.txt';p.write_text('user file')
        with self.assertRaises(PolicyError):self.m.stage()
        self.assertEqual(p.read_text(),'user file');p.unlink()
        self.m.stage()
        p.write_text('new edits')
        with self.assertRaises(PolicyError):self.m.apply()
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
    def test_compile_failure_rolls_back(self):
        self.m.stage()
        original=self.m.compile
        def compile():
            if self.git('rev-parse','HEAD')==self.new:raise PolicyError('fixture failure')
            original()
        with patch.object(self.m,'compile',side_effect=compile):
            with self.assertRaises(PolicyError):self.m.apply()
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.m.status()['state']['phase'],'staged')
    def transfer_fixture(self, fail=False, bad_stamp=False):
        # Real Git commits with a small synthetic builder; no cargo/network.
        self.git('switch','main')
        (self.root/'transfer').mkdir(exist_ok=True)
        (self.root/'transfer/Cargo.toml').write_text('[package]\nname = "fixture"\n')
        (self.root/'scripts').mkdir(exist_ok=True)
        (self.root/'.gitignore').write_text('extension/schemas/gschemas.compiled\n/libexec/\n')
        script=self.root/'scripts/build-transfer.sh'
        script.write_text('set -eu\nmkdir -p libexec\nprintf x > libexec/liquid-transfer\nchmod 755 libexec/liquid-transfer\n'+
            ('echo stale > libexec/liquid-transfer.rev\n' if bad_stamp else 'git rev-parse HEAD > libexec/liquid-transfer.rev\n') if not fail else 'exit 1\n')
        self.commit('3.0.1')
        self.new=self.git('rev-parse','HEAD');self.git('tag','v3.0.1')
        self.git('switch','--detach',self.old)
        self.m.release=lambda:'v3.0.1'
    def test_transfer_built_on_upgrade_and_verified(self):
        self.transfer_fixture()
        self.m.stage()
        self.assertEqual(self.m.apply()['phase'],'applied')
        self.assertTrue(self.m.transfer_ready(self.new))
        self.assertEqual(self.m.rollback()['phase'],'staged')
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
    def test_transfer_rollback_rebuilds_previous_revision(self):
        self.transfer_fixture()
        # Install an earlier transfer-capable checkout before staging.
        self.git('switch','--detach',self.old)
        (self.root/'transfer').mkdir()
        (self.root/'transfer/Cargo.toml').write_text('[package]\nname = "oldfixture"\n')
        (self.root/'scripts').mkdir()
        (self.root/'.gitignore').write_text('extension/schemas/gschemas.compiled\n/libexec/\n')
        (self.root/'scripts/build-transfer.sh').write_text('set -eu\nmkdir -p libexec\nprintf old > libexec/liquid-transfer\nchmod 755 libexec/liquid-transfer\ngit rev-parse HEAD > libexec/liquid-transfer.rev\n')
        self.commit('2.9.3-rc.2');self.old=self.git('rev-parse','HEAD')
        self.m.compile()
        self.m.ensure_transfer()
        self.assertTrue(self.m.transfer_ready(self.old))
        self.m.stage()
        self.assertEqual(self.m.apply()['phase'],'applied')
        self.assertTrue(self.m.transfer_ready(self.new))
        self.assertEqual(self.m.rollback()['phase'],'staged')
        self.assertTrue(self.m.transfer_ready(self.old))
        self.assertEqual((self.root/'libexec/liquid-transfer').read_text(),'old')
    def test_verified_package_without_cargo(self):
        self.transfer_fixture(fail=True)
        self.m.stage()
        def install_prebuilt():
            binary=self.root/'libexec/liquid-transfer'
            binary.parent.mkdir(exist_ok=True)
            binary.write_text('verified package')
            binary.chmod(0o755)
            binary.with_suffix('.rev').write_text(self.new)
        self.assertEqual(self.m.apply(after_switch=install_prebuilt)['phase'],'applied')
        self.assertTrue(self.m.transfer_ready(self.new))
    def test_package_wrong_revision_does_not_fallback_to_build(self):
        self.transfer_fixture()
        self.m.stage()
        def install_invalid():
            binary=self.root/'libexec/liquid-transfer'
            binary.parent.mkdir(exist_ok=True)
            binary.write_text('bad package')
            binary.chmod(0o755)
            binary.with_suffix('.rev').write_text('wrong')
        with self.assertRaises(PolicyError):self.m.apply(after_switch=install_invalid)
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.m.status()['state']['phase'],'staged')
    def test_transfer_build_failure_rolls_back(self):
        self.transfer_fixture(fail=True)
        self.m.stage()
        with self.assertRaises(PolicyError): self.m.apply()
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.m.status()['state']['phase'],'staged')
    def test_transfer_stale_stamp_refuses_update(self):
        self.transfer_fixture(bad_stamp=True)
        self.m.stage()
        with self.assertRaises(PolicyError): self.m.apply()
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.m.status()['state']['phase'],'staged')
    def test_quiet_required(self):
        real=Maintenance(self.root,self.store,release=lambda:'v3.0.0')
        with patch.object(real,'_run',return_value=UUID):
            with self.assertRaises(PolicyError):real.require_quiet()
        self.assertGreater(version('3.0.0'),version('3.0.0-rc.2'))
        self.assertGreater(version('3.0.0-rc.2'),version('3.0.0-rc.1'))
    def test_active_component_probe(self):
        import os
        real=Maintenance(self.root,self.store)
        proc=Path(self.tmp.name)/'proc';proc.mkdir()
        p=proc/str(os.getpid()+100000);p.mkdir()
        nul=bytes([0])
        (p/'cmdline').write_bytes(nul.join([b'/usr/bin/python3',os.fsencode(self.root/'app/drop_hub.py'),b'']))
        self.assertEqual(real.active_components(proc),{'local application or CLI'})
        config=Path(self.tmp.name)/'config'
        with patch.dict(os.environ,{'XDG_CONFIG_HOME':str(config)}):
            (p/'cmdline').write_bytes(nul.join([b'/usr/bin/python3',b'-I',os.fsencode(config/'liquid-shell/browser-components/v1/google-chrome/host'),b'']))
            self.assertEqual(real.active_components(proc),{'browser native host'})
        (p/'cmdline').write_bytes(nul.join([b'/usr/bin/python3',b'/tmp/unrelated.py',b'']))
        self.assertEqual(real.active_components(proc),set())
    def test_real_proc_cmdline(self):
        real=Maintenance(self.root,self.store)
        app=self.root/'app';app.mkdir()
        script=app/'drop_hub.py';script.write_text('import time; time.sleep(60)')
        process=subprocess.Popen([sys.executable,str(script)])
        try:
            proc=Path(self.tmp.name)/'proc-real';proc.mkdir()
            (proc/str(process.pid)).symlink_to(Path('/proc')/str(process.pid),target_is_directory=True)
            self.assertEqual(real.active_components(proc),{'local application or CLI'})
        finally:
            process.terminate();process.wait(timeout=5)
    def test_quiet_failure_inside_lock_preserves_checkout(self):
        self.m.stage()
        import contextlib
        held=False
        @contextlib.contextmanager
        def lock():
            nonlocal held
            held=True
            try:yield
            finally:held=False
        def quiet():
            self.assertTrue(held)
            raise PolicyError('component still active')
        with patch.object(self.m,'lock',lock),patch.object(self.m,'require_quiet',quiet):
            with self.assertRaises(PolicyError):self.m.apply()
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.m.status()['state']['phase'],'staged')
    def test_ui_preflight_and_expected_target(self):
        self.m.stage()
        with self.assertRaises(PolicyError):self.m.prepare_ui('apply','0'*40)
        self.assertEqual(self.m.prepare_ui('apply',self.new)['target'],self.new)
        with self.assertRaises(PolicyError):self.m.apply('0'*40)
        self.assertEqual(self.git('rev-parse','HEAD'),self.old)
        self.assertEqual(self.git('rev-parse','refs/liquid-shell/previous'),self.old)
        self.assertEqual(self.git('rev-parse','refs/liquid-shell/target'),self.new)
    def test_worker_wait_and_switch(self):
        import os
        self.m.stage()
        reader,writer=os.pipe()
        os.close(writer)
        with os.fdopen(reader,'rb') as stream:
            original=self.m._run
            with patch.object(self.m,'_run',wraps=original) as wrapped:
                def run(args,timeout=20):
                    if args[0]=='gnome-extensions':return ''
                    return original(args,timeout)
                wrapped.side_effect=run
                self.assertTrue(self.m.ui_worker('apply',self.new,stream)['ok'])
        self.assertEqual(self.git('rev-parse','HEAD'),self.new)
        self.assertTrue(self.m.last_result()['ok'])
    def test_no_release(self):
        self.m.release=lambda:None
        self.assertFalse(self.m.check()['available'])
        with self.assertRaises(PolicyError):self.m.stage()
if __name__=='__main__':unittest.main()
