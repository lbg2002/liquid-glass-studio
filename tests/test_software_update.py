"""Exercise real Git and directory installs without touching a desktop or network."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'sdk'))
from liquid_island import software_update as flow, update_package as pkg
from liquid_island.maintenance import Maintenance, UUID, latest_release
from liquid_island.policy import PolicyError, GrantStore


class Response(io.BytesIO):
    def geturl(self):
        return 'https://release-assets.githubusercontent.com/test'


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home/'installed'
        self.new = self.home/'next'
        self.manager = Maintenance(self.root, GrantStore(self.home/'state'), release=lambda: 'v3.5.0')
        self.events = []
        for folder, v in ((self.root, '3.4.1'), (self.new, '3.5.0')):
            for name, text in {
                'extension/metadata.json': json.dumps({'version-name': v, 'uuid': UUID}),
                'extension/schemas/t.gschema.xml': '<schemalist><schema id="org.test.Fixture" path="/org/test/"/></schemalist>',
                'app/main.py': '# ' + v,
                'bin/liquid-shell': 'binary',
                pkg.SERVICE: 'service ' + v,
                pkg.MARKER: 'a'*40,
            }.items():
                target = folder/name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
                target.chmod(0o755)
            (folder/pkg.MANIFEST).write_text(json.dumps(pkg.inventory(folder)))
        self.bundle()

    def bundle(self):
        stream = io.BytesIO()
        with tarfile.open(mode='w:gz', fileobj=stream) as tar:
            tar.add(self.new, arcname=pkg.PREFIX)
        self.data = stream.getvalue()
        name = 'liquid-shell-3.5.0.tar.gz'
        self.release = dict(tag_name='v3.5.0', id=101, draft=False, prerelease=False,
                            body='## 本次更新\n- **新增** [按键](https://example.org)\n## 安装\n说明',
                            assets=[dict(name=name, state='uploaded', size=len(self.data),
                                         browser_download_url=pkg.BASE+'/v3.5.0/'+name,
                                         digest='sha256:'+hashlib.sha256(self.data).hexdigest())])
        self.token = flow.identity(self.release)

    def run_update(self):
        r, w = os.pipe()
        os.close(w)
        original = self.manager._run
        self.shell = []
        def run(args, timeout=20):
            if args[0] != 'gnome-extensions':
                return original(args, timeout)
            self.shell.append(args[1])
            return UUID if 'disable' not in self.shell else ''
        with os.fdopen(r, 'rb') as src, patch.object(flow, 'latest_release', return_value=self.release), \
                patch.object(flow, 'pause_receiver', return_value=False), \
                patch.object(self.manager, '_run', side_effect=run), \
                patch('urllib.request.urlopen', return_value=Response(self.data)):
            return flow.upgrade(self.manager, 'v3.5.0', self.token, src,
                                lambda event, data: self.events.append(event))

    def test_legacy_git_receiver_repair(self):
        (self.root/'extension/metadata.json').write_bytes((self.new/'extension/metadata.json').read_bytes())
        (self.root/pkg.SERVICE).unlink()
        head = 'a'*40
        self.release['target_commitish'] = head
        with patch('urllib.request.urlopen', return_value=Response(self.data)):
            pkg.repair_git_service(self.root, self.release, lambda: head)
        self.assertEqual((self.root/pkg.SERVICE).read_text(), 'service 3.5.0')
        self.assertEqual((self.root/'app/main.py').read_text(), '# 3.4.1')
        for initial, final in ((head, 'b'*40), ('b'*40, 'b'*40)):
            self.release['target_commitish'] = initial
            with patch('urllib.request.urlopen', return_value=Response(self.data)), self.assertRaises(PolicyError):
                pkg.repair_git_service(self.root, self.release, iter([initial, final]).__next__)
            self.assertEqual((self.root/pkg.MARKER).read_text(), head)

    def test_archive(self):
        self.assertIn('3.5.0', self.run_update())
        self.assertEqual(self.manager.current_version(), '3.5.0')
        pkg.verify_inventory(self.root)
        self.assertEqual(self.events, ['download', 'verify', 'ready'])
        self.assertEqual(self.shell[-1], 'enable')

    def test_git(self):
        from liquid_island.maintenance import REPO
        git = self.manager.git
        git('init', '-q')
        git('remote', 'add', 'origin', REPO)
        (self.root/'.gitignore').write_text('libexec/\nextension/schemas/gschemas.compiled\n')
        (self.root/pkg.MANIFEST).unlink()
        def commit():
            git('add', '.')
            git('-c', 'user.name=QA', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'fixture')
            return git('rev-parse', 'HEAD')
        (self.root/'transfer').mkdir()
        (self.root/'transfer/Cargo.toml').write_text('[package]\nname = "fixture"\n')
        before = commit()
        for name in ('app/main.py', 'extension/metadata.json'):
            shutil.copy2(self.new/name, self.root/name)
        target = commit()
        git('switch', '--detach', before)
        (self.new/pkg.MARKER).write_text(target)
        (self.new/pkg.MANIFEST).write_text(json.dumps(pkg.inventory(self.new)))
        self.bundle()
        with patch.object(self.manager, 'fetch', return_value=target):
            self.run_update()
        self.assertEqual(self.manager.clean(), target)
        self.assertEqual((self.root/pkg.MARKER).read_text(), target)
        self.assertEqual((self.root/pkg.SERVICE).read_text(), 'service 3.5.0')

    def test_modified_install_preserved(self):
        (self.root/'local.txt').write_text('keep')
        with self.assertRaises(PolicyError):
            self.run_update()
        self.assertEqual((self.root/'local.txt').read_text(), 'keep')
        self.assertEqual(self.manager.current_version(), '3.4.1')

    def test_review_invalidated(self):
        self.release['body'] = 'changed'
        with self.assertRaises(PolicyError):
            self.run_update()
        self.assertFalse(self.events)

    def test_corrupt_download(self):
        self.data = b'X'*len(self.data)
        with self.assertRaises(PolicyError):
            self.run_update()
        self.assertEqual(self.manager.current_version(), '3.4.1')
        self.assertNotIn('ready', self.events)

    def test_busy_reenables_shell(self):
        with patch.object(self.manager, 'active_components', side_effect=[set(), {'host'}]):
            with self.assertRaises(PolicyError):
                self.run_update()
        self.assertEqual(self.manager.current_version(), '3.4.1')
        self.assertEqual(self.shell[-1], 'enable')

    def test_notes_and_restricted_source(self):
        with patch.object(flow, 'latest_release', return_value=self.release):
            self.assertEqual(flow.check(self.manager)['notes'], '•  新增 按键')
        self.release['assets'][0]['browser_download_url'] = 'https://example.com/file'
        with self.assertRaises(PolicyError):
            flow.identity(self.release)
        self.release['prerelease'] = True
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(self.release).encode())) as mock:
            mock.return_value.geturl = lambda: 'https://api.github.com/repos/lbg2002/liquid-glass-studio/releases/latest'
            with self.assertRaises(PolicyError):
                latest_release()

    def test_no_external_links(self):
        (self.new/'other').symlink_to('/tmp')
        self.bundle()
        with self.assertRaises(PolicyError):
            self.run_update()
        self.assertNotIn('ready', self.events)


if __name__ == '__main__':
    unittest.main()
