"""Selected adapters drive real preset dependencies and old formats still load."""
import csv,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace
from app import main,presets
from app.preparation_builtins import legacy_plan

class GenericPreparationPresetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.pref=patch.object(main,'RUNS_DIR',self.root/'prefs/runs');self.pref.start();self.addCleanup(self.pref.stop)
        self.app=main.ProMSApp();self.app.update();self.addCleanup(self.app.destroy);self.app._show_page('presets');self.app.update();self.panel=self.app.preset_panel
    def test_selected_protein_adapter_does_not_promise_an_acetyl_output(self):
        panel=self.panel;panel.preparation_settings=legacy_plan(options={'mode':'protein'}).to_dict()
        for key,var in panel.stage_vars.items():var.set(key in ('maxquant_import','preprocess','acetyl'))
        self.assertEqual(set(panel._required_input_fields()),{'label','protein_maxquant_dir','ace_file'})
        plan=panel._snapshot('selected protein');produced=presets.stage_produced_inputs(presets.STAGES['maxquant_import'],plan)
        self.assertEqual(set(produced),{'protein_file','design_file'})
    def test_modern_and_legacy_source_csv_columns_both_import(self):
        for field in ('preparation_source','maxquant_dir'):
            file=self.root/(field+'.csv')
            with file.open('w',encoding='utf-8-sig',newline='') as f:
                writer=csv.writer(f);writer.writerow(('label',field));writer.writerow((field,str(self.root)))
            with patch('app.preset_ui.filedialog.askopenfilename',return_value=str(file)):self.panel._import_csv()
        self.assertEqual(len(self.panel.rows),2)
        self.assertTrue(all(row['preparation_source']==str(self.root) for row in self.panel.rows.values()))
    def test_schema4_maxquant_recipe_migrates_to_general_plan(self):
        folder=self.root/'recipes';folder.mkdir()
        (folder/'old.json').write_text(json.dumps({'schema_version':4,'name':'old MQ','stages':['maxquant_import'],'design_file':'','analysis':{},'plot':{},'maxquant_settings':{'localization_min':'0.88'}}),encoding='utf-8')
        with patch.object(presets,'PRESETS_DIR',folder):
            old=presets.load_presets()[0];self.assertEqual(old.preparation_settings['source_key'],'maxquant')
            self.assertEqual(old.preparation_settings['dataset_options']['acetyl']['localization_min'],'0.88')
            path=presets.save_preset(replace(old,name="migrated MQ"));self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['schema_version'],presets.PRESET_SCHEMA_VERSION)
    def test_preset_popup_selects_datasets_without_starting_analysis(self):
        panel=self.panel
        for key,var in panel.stage_vars.items():var.set(key in ('maxquant_import','preprocess'))
        dialog=panel._maxquant_settings();self.app.update()
        def descendants(widget):
            for child in widget.winfo_children():yield child;yield from descendants(child)
        import tkinter.ttk as ttk
        checks=[w for w in descendants(dialog) if isinstance(w,ttk.Checkbutton) and w.cget('text')=='乙酰化组'];self.assertEqual(len(checks),1);checks[0].invoke()
        buttons=[w for w in descendants(dialog) if isinstance(w,ttk.Button) and w.cget('text')=='保存设置'];buttons[0].invoke();self.app.update()
        self.assertEqual(panel.preparation_settings['datasets'],('protein',))
        self.assertFalse(self.app.running);self.assertIsNone(self.app.results['preprocess'])

if __name__=='__main__':unittest.main()
