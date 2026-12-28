import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.github_updater import SELF_SPEC, fetch_module_releases, install_module_release
from core.update_packages import RUNTIME_SPEC, deploy_plugin, download
from scripts.release_tool import build_code_package


class Updates(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.mod = self.base / 'test'
        self.old = self.mod / 'releases' / 'v1.0.0'
        self.old.mkdir(parents=True)
        (self.old/'release-meta.json').write_text('{}')
        (self.mod/'current.txt').write_text('v1.0.0')
        auth = patch('core.github_updater.resolve_token', return_value=('', 'none'))
        auth.start()
        self.addCleanup(auth.stop)

    def test_one_page_stable_only(self):
        data = [{'tag_name': tag, 'prerelease': beta, 'assets':[dict(name=name,url='asset')]}
                for tag,beta,name in [('v1.0.0',False,'PASS.Studio.v1.0.0.exe'),
                ('v1.1.0',True,'PASS.Studio.v1.1.0.exe'),
                ('PASS-Runtime/v1.0.0',False,'PASS-Runtime-v1.0.0-win64.zip')]]
        pages = {}
        with patch('core.github_updater._api_request', return_value=io.BytesIO(json.dumps(data).encode())) as api:
            for spec in (SELF_SPEC,RUNTIME_SPEC):
                rows = fetch_module_releases(self.base,spec,pages=pages)['releases']
                self.assertEqual([r['tag'] for r in rows],['v1.0.0'])
            self.assertEqual(api.call_count,1)
            self.assertEqual(fetch_module_releases(self.base,SELF_SPEC,pages=pages,preview=True)['releases'][0]['tag'],'v1.1.0')

    def test_missing_bad_hash(self):
        with patch('core.github_updater._api_request', return_value=io.BytesIO(b'x')):
            for d in ('','sha256:'+'0'*64):
                with self.assertRaises(ValueError):
                    download(self.base,{'asset':dict(name='x.zip',apiUrl='asset',digest=d)},self.base)
        self.assertTrue(self.old.is_dir())

    def test_pointer_failure(self):
        tmp = self.base/'tmp'
        stage = tmp/'stage'
        stage.mkdir(parents=True)
        with patch.object(Path,'replace',side_effect=PermissionError('locked')):
            with self.assertRaises(PermissionError):
                deploy_plugin(self.mod,stage,'v1.1.0',tmp)
        self.assertTrue(self.old.is_dir())
        self.assertEqual((self.mod/'current.txt').read_text(),'v1.0.0')

    def install(self, corrupt=False):
        dep = self.old/'old'/'runtime'/'large.bin'
        dep.parent.mkdir(parents=True)
        dep.write_bytes(b'bad' if corrupt else b'old')
        full = self.base/'full.zip'
        with zipfile.ZipFile(full,'w') as z:
            z.writestr('new/start.cmd',b'new')
            z.writestr('new/runtime/large.bin',b'old')
        code = build_code_package(full,'v1.1.0')
        def asset(p):
            return dict(name=p.name,apiUrl=str(p),digest='sha256:'+hashlib.sha256(p.read_bytes()).hexdigest())
        release = dict(tag='v1.1.0',asset=asset(full),code=dict(asset=asset(code)))
        with patch('core.github_updater._api_request',side_effect=lambda path,**kw:open(path,'rb')) as api:
            install_module_release(self.base,self.base,dict(id='test',name='test',entryGlobs=['start.cmd']),release)
            self.assertEqual(api.call_count,2 if corrupt else 1)
        self.assertEqual((self.mod/'current.txt').read_text().strip(),'v1.1.0')
        self.assertEqual([x.name for x in self.old.parent.iterdir()],['v1.1.0'])
        self.assertEqual((self.old.parent/'v1.1.0/new/runtime/large.bin').read_bytes(),b'old')

    def test_reuse(self):
        self.install()

    def test_full_when_corrupt(self):
        self.install(True)

    def test_user_files_and_conflicts(self):
        for tool, folder in (('prm-pass','data/runs'),('dia-nn-pass','config')):
            module = self.base/tool
            old = module/'releases/v1.0.0'
            work = module/'pending'
            stage = work/'stage'
            for root in [old,stage]:
                (root/'app'/folder).mkdir(parents=True)
                (root/'app/open.exe').write_bytes(b'program')
                (root/'release-meta.json').write_text(json.dumps({'entry':'app/open.exe'}))
            file = Path('app')/folder/'experiment.xlsx'
            (old/file).write_bytes(b'original')
            (stage/file).write_bytes(b'different')
            with self.assertRaises(ValueError):
                deploy_plugin(module,stage,'v1.1.0',work)
            self.assertEqual((old/file).read_bytes(),b'original')
            (stage/file).unlink()
            deploy_plugin(module,stage,'v1.1.0',work)
            self.assertFalse(old.exists())
            self.assertEqual((old.parent/'v1.1.0'/file).read_bytes(),b'original')
