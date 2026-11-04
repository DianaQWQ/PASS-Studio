"""Background choices survive project restore and saved batch presets."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app import main,presets

class DavidBackgroundUITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for module,key,value in ((main,'RUNS_DIR',self.root/'runs'),(presets,'PRESETS_DIR',self.root/'presets')):
            p=patch.object(module,key,value);p.start();self.addCleanup(p.stop)
        self.app=main.ProMSApp();self.app.withdraw();self.addCleanup(self.app.destroy)
    def test_david_background_choices_restore_without_email(self):
        self.app._show_page('david');panel=self.app.david_panel
        self.assertEqual(panel.id_type_var.get(),'RefSeq Protein（自动去版本号）')
        fields={'background_mode':'导入自定义背景文件','background_file':'background.txt','foreground_file':'PNAD.txt','loc_policy':'前景和背景均去除 LOC','connection_mode':'直接连接（不使用代理）'}
        for key,value in fields.items():getattr(panel,key+'_var').set(value)
        panel.email_var.set('ephemeral@example.invalid')
        state=self.app.capture_workspace();self.assertNotIn('ephemeral@example.invalid',json.dumps(state))
        self.app.apply_workspace(state);self.app.update()
        for key,value in fields.items():self.assertEqual(getattr(self.app.david_panel,key+'_var').get(),value)
        self.assertEqual(self.app.david_panel.email_var.get(),'ephemeral@example.invalid')
    def test_batch_preset_roundtrip_background_files_and_id_type(self):
        self.app._show_page('presets');panel=self.app.preset_panel
        panel.stage_vars['david_enrichment'].set(True)
        values={'id_type':'RefSeq Protein（自动去版本号）','species':'Siniperca chuatsi','background_mode':'导入自定义背景文件','background_file':'background.txt','foreground_file':'PNAD.txt','loc_policy':'前景和背景均去除 LOC','connection_mode':'直接连接（不使用代理）'}
        for key,value in values.items():panel.david_vars[key].set(value)
        preset=panel._snapshot('Background batch')
        self.assertEqual(preset.david_settings['id_type'],'REFSEQ_PROTEIN')
        self.assertEqual(preset.david_settings['background_mode'],'file')
        path=presets.save_preset(preset);saved=next(item for item in presets.load_presets() if item.name==preset.name)
        self.assertEqual(saved.david_settings['foreground_file'],'PNAD.txt')
        self.assertEqual(saved.david_settings['loc_policy'],'exclude')
        self.assertEqual(saved.david_settings['connection_mode'],'direct')

if __name__=='__main__':unittest.main()
