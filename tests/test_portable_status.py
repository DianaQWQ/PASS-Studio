"""Portable builds expose product version and never require an external R path."""
import json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app.desktop_api import DesktopState
from app.version import APP_VERSION

class PortableStatusTests(unittest.TestCase):
    def test_r_child_temp_has_no_spaces_with_spaced_profile(self):
        from app.portable_runtime import r_temp_dir
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);private=root/'中文 空格 profile'/'tmp'
            with patch.dict(os.environ,{'TEMP':str(private),'TMP':str(private),'TMPDIR':str(private),'LOCALAPPDATA':str(root/'LocalAppData')}):
                selected=r_temp_dir()
                self.assertNotIn(' ',str(selected));self.assertTrue(selected.is_dir())
                self.assertEqual(os.environ['TEMP'],str(private))
    def test_current_desktop_has_no_legacy_channel(self):
        with tempfile.TemporaryDirectory() as folder:
            state=DesktopState(Path(folder)/'settings.json')
            with self.assertRaisesRegex(ValueError,'旧窗口入口已移除'):state.open_legacy()
        root=Path(__file__).resolve().parents[1]
        self.assertNotIn('api("legacy"',(root/'frontend/src/App.tsx').read_text(encoding='utf-8'))
        self.assertNotIn("sys.argv[1]=='--legacy'",(root/'packaging/launcher.py').read_text(encoding='utf-8'))
        self.assertNotIn('-m app.main',(root/'Start-Legacy.cmd').read_text(encoding='utf-8'))
    def test_portable_ignores_old_external_r_without_changing_preferences(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);settings=root/'web.json'
            original=json.dumps({'project':'test','results_root':str(root/'results'),'rscript':str(root/'old/Rscript.exe')}).encode()
            settings.write_bytes(original)
            bundled=str(root/'bundle/Rscript.exe')
            with patch.object(sys,'frozen',True,create=True),patch.dict(os.environ,{'PROMS_PASS_RSCRIPT':bundled}),patch('app.desktop_api.probe_runtime') as probe:
                state=DesktopState(settings)
                self.assertEqual(state.settings['rscript'],'')
                self.assertEqual(os.environ['PROMS_PASS_RSCRIPT'],bundled)
                boot=state.bootstrap()
                self.assertTrue(boot['portable'])
                self.assertEqual(boot['version'],APP_VERSION)
                probe.assert_not_called()
                with self.assertRaisesRegex(ValueError,'无需配置'):
                    state.check_runtime({'path':str(root/'external/Rscript.exe'),'save':True})
            self.assertEqual(settings.read_bytes(),original)

    def test_source_build_keeps_optional_developer_runtime_controls(self):
        with tempfile.TemporaryDirectory() as folder:
            state=DesktopState(Path(folder)/'settings.json')
            boot=state.bootstrap()
            self.assertFalse(boot['portable'])
            self.assertEqual(boot['version'],APP_VERSION)
