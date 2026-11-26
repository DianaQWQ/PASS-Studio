"""Selected adapters drive real preset dependencies and old formats still load."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import replace
from app import presets
from app.desktop_api import DesktopState
from app.preparation_builtins import legacy_plan
from app.workflow_config import compile_workflow

class GenericPreparationPresetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
    def test_selected_protein_adapter_does_not_promise_an_acetyl_output(self):
        plan = presets.WorkflowPreset('selected protein', ('maxquant_import', 'preprocess', 'acetyl'),
                                      '', {}, {}, source_layout='separate',
                                      preparation_settings=legacy_plan(options={'mode': 'protein'}).to_dict())
        self.assertEqual(set(compile_workflow(plan).required), {'protein_maxquant_dir', 'ace_file'})
        produced = presets.stage_produced_inputs(presets.STAGES['maxquant_import'], plan)
        self.assertEqual(set(produced),{'protein_file','design_file'})
    def test_modern_and_legacy_source_csv_columns_both_import(self):
        batch = DesktopState(self.root / 'settings.json').batch
        for field in ('preparation_source','maxquant_dir'):
            with self.subTest(field=field):
                row, = batch.import_csv({'text': f'label,{field}\nsource,"{self.root}"\n'})['items']
                self.assertEqual(row['preparation_source'], str(self.root))
    def test_schema4_maxquant_recipe_migrates_to_general_plan(self):
        folder=self.root/'recipes';folder.mkdir()
        (folder/'old.json').write_text(json.dumps({'schema_version':4,'name':'old MQ','stages':['maxquant_import'],'design_file':'','analysis':{},'plot':{},'maxquant_settings':{'localization_min':'0.88'}}),encoding='utf-8')
        with patch.object(presets,'PRESETS_DIR',folder):
            old=presets.load_presets()[0];self.assertEqual(old.preparation_settings['source_key'],'maxquant')
            self.assertEqual(old.preparation_settings['dataset_options']['acetyl']['localization_min'],'0.88')
            path=presets.save_preset(replace(old,name="migrated MQ"));self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['schema_version'],presets.PRESET_SCHEMA_VERSION)

if __name__=='__main__':unittest.main()
