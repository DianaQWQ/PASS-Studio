"""The new web workspace delegates execution and cache validation to the batch engine."""
import copy
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from app import presets
from app.desktop_api import DesktopState
from app.desktop_batch import CSV_FIELDS, config_shape
from app.proteomics import PipelineError, RunResult


class DesktopBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='proms-web-batch-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ, {'PROMS_PASS_USER_SETTINGS':str(self.root/'preferences.json')})
        self.environment.start(); self.addCleanup(self.environment.stop)
        self.preset_path = patch.object(presets,'PRESETS_DIR',self.root/'presets')
        self.preset_path.start(); self.addCleanup(self.preset_path.stop)
        self.state = DesktopState(self.root/'workspace.json')
        self.state.settings = {'project':'批次测试','results_root':str(self.root/'results'),'rscript':''}
        self.batch = self.state.batch
        self.config = self.batch.catalog()['config']
        self.config['preset'].update(name='界面批次',stages=['protein_pca'],workflow_mode='custom',source_layout='separate')
        self.input = self.root/'source'; self.input.mkdir()
        (self.input/'immutable.txt').write_text('input',encoding='utf-8')
        self.config['items'] = [{'label':'一组','preprocess_dir':str(self.input)},{'label':'二组','preprocess_dir':str(self.input)}]

    def run_batch(self, config=None):
        self.batch.start({'config':config or self.config,'workspace':dict(self.state.settings)})
        deadline=time.monotonic()+20
        while self.state.job['status']=='running' and time.monotonic()<deadline: time.sleep(.02)
        self.assertNotEqual(self.state.job['status'],'running')
        return copy.deepcopy(self.state.job)

    def stage(self, context):
        from app.output_paths import new_run_dir
        folder=new_run_dir('pca')
        table=folder/'plot_data.csv'; table.write_text('sample,PC1\nS1,1\n',encoding='utf-8')
        return RunResult(folder,{'status':'complete'},{'实际绘图数据':table},'verified adapter fixture')

    def test_all_original_csv_columns_round_trip_and_legacy_alias(self):
        self.assertEqual(self.batch.catalog()['draft_error'],'')
        from app.preset_ui import CSV_FIELDS as legacy
        self.assertEqual(CSV_FIELDS,legacy)
        self.assertEqual(CSV_FIELDS[-1],'graph_inputs')
        row={k:'value,\n'+str(i) for i,k in enumerate(CSV_FIELDS)}
        c={**self.config,'items':[row]}
        encoded=self.batch.export_csv({'config':c})['text']
        self.assertEqual(self.batch.import_csv({'text':encoded})['items'],[row])
        old=self.batch.import_csv({'text':'label,maxquant_dir\nold,D:/source\n'})['items'][0]
        self.assertEqual(old['preparation_source'],'D:/source')

    def test_drafts_are_separate_and_guard_against_project_switch(self):
        self.batch.save_draft({'config':self.config,'workspace':dict(self.state.settings)})
        original=self.batch.draft_path.read_bytes()
        self.state.settings['project']='其他项目'
        self.assertEqual(self.batch.catalog()['config']['items'],[])
        with self.assertRaisesRegex(PipelineError,'项目已切换'):
            self.batch.save_draft({'config':self.config,'workspace':{'project':'批次测试','results_root':self.state.settings['results_root']}})
        self.assertEqual(self.batch.draft_path.read_bytes(),original)
        self.assertFalse(self.state.drafts_path.exists())

    def test_privacy_and_invalid_fields_are_rejected_before_draft_or_run(self):
        for patch_value in ({'email':'person@example.invalid'},{'items':[{'label':'email@example.invalid'}]},{'items':[{'label':'x','unknown':'x'}]}):
            with self.subTest(patch=patch_value),self.assertRaises(PipelineError):config_shape({**self.config,**patch_value})
        c=copy.deepcopy(self.config); c['items'][0]['gene_set_inputs']='{"email":"hidden@example.invalid"}'
        with self.assertRaises(PipelineError):config_shape(c)
        self.assertFalse(self.batch.draft_path.exists())

    def test_compiled_inputs_follow_modules_and_preserve_hidden_drafts(self):
        self.config['items'][0]['protein_file']='hidden.xlsx'
        plan=self.batch.plan({'config':self.config})
        self.assertEqual(plan['required'],['preprocess_dir'])
        self.assertEqual(plan['rows'][0]['missing'],[])
        self.assertEqual(config_shape(self.config)['items'][0]['protein_file'],'hidden.xlsx')
        self.config['preset']['stages']=['preprocess','volcano']
        plan=self.batch.plan({'config':self.config})
        self.assertIn('protein_file',plan['required']);self.assertNotIn('preprocess_dir',plan['required'])

    def test_preset_management_uses_original_format_and_backup(self):
        raw=self.config['preset']; self.batch.manage({'action':'save','preset':raw})
        stored=presets.load_presets()[0]
        exported=json.loads(self.batch.manage({'action':'export','preset':raw})['text'])
        self.assertEqual(presets.decode_preset(exported),stored)
        raw={**raw,'name':'改名'}
        self.batch.manage({'action':'update','name':'界面批次','preset':raw})
        self.assertEqual(presets.load_presets()[0].name,'改名')
        self.assertTrue(list((presets.PRESETS_DIR/'.history').glob('*.json')))

    def test_running_job_blocks_other_operations_and_stale_project_run(self):
        self.state.job={'status':'running'}
        with self.assertRaisesRegex(PipelineError,'已有任务'):self.batch.start({'config':self.config,'workspace':self.state.settings})
        with self.assertRaisesRegex(PipelineError,'运行中'):self.batch.manage({'action':'save','preset':self.config['preset']})
        with self.assertRaisesRegex(PipelineError,'项目已切换'):self.batch.start({'config':self.config,'workspace':{'project':'wrong'}})

    def test_partial_run_resume_reuses_completed_outputs_and_keeps_source(self):
        calls=[]
        def execute(context):
            calls.append(context.item.label)
            if calls==['一组','二组']:raise PipelineError('受控行失败')
            return self.stage(context)
        stage=replace(presets.STAGES['protein_pca'],executor=execute)
        with patch.dict(presets.STAGES,{'protein_pca':stage}):
            first=self.run_batch()
            self.assertEqual(first['status'],'partial',first)
            self.assertEqual([r['status'] for r in first['batch']['rows']],['complete','failed'])
            history=self.batch.history(); self.assertEqual(len(history),1);self.assertTrue(history[0]['resumable'])
            before={p:p.read_bytes() for p in Path(first['batch']['run_dir']).glob('*') if p.is_file()}
            resumed=self.batch.restore({'id':history[0]['id'],'action':'resume'})
            # The client cannot change the authoritative resume configuration.
            resumed['items'][0]['label']='tampered'
            second=self.run_batch(resumed)
            self.assertEqual(second['status'],'complete',second)
            self.assertEqual(calls,['一组','二组','二组'])
            self.assertNotEqual(first['task_id'],second['task_id'])
            self.assertTrue(all(p.read_bytes()==data for p,data in before.items()))
            self.assertTrue(all(not h['resumable'] for h in self.batch.history()))
            self.assertTrue(self.batch.artifacts({'task':second['task_id']})['files'])
            copied=self.batch.restore({'task':second['task_id'],'action':'copy'})
            self.assertEqual((copied['resume_id'],copied['replot_id']),('',''))
            self.assertEqual((self.input/'immutable.txt').read_text(),'input')
            self.state.settings['project']='别的项目'
            with self.assertRaises(PipelineError):self.batch.restore({'id':history[0]['id'],'action':'resume'})

    def test_replot_reexecutes_changed_graph_and_strictly_checks_inputs(self):
        stage=replace(presets.STAGES['protein_pca'],executor=self.stage)
        with patch.dict(presets.STAGES,{'protein_pca':stage}):
            first=self.run_batch(); self.assertEqual(first['status'],'complete',first)
            identity=self.batch.history()[0]['id']
            config=self.batch.restore({'id':identity,'action':'replot'})
            config['preset']['graph_settings']={'protein_pca':{'font_size':'14'}}
            second=self.run_batch(config);self.assertEqual(second['status'],'complete',second)
            config=self.batch.restore({'id':identity,'action':'replot'})
            config['items'][0]['label']='changed'
            third=self.run_batch(config);self.assertEqual(third['status'],'failed')
            self.assertTrue(third['error'])

    def test_cancellation_uses_shared_event_and_records_remaining_rows(self):
        def cancel(context):
            self.state.cancel_event.set()
            raise PipelineError('已取消')
        stage=replace(presets.STAGES['protein_pca'],executor=cancel)
        with patch.dict(presets.STAGES,{'protein_pca':stage}):
            result=self.run_batch();self.assertEqual(result['status'],'cancelled',result)
            self.assertEqual(len(result['batch']['rows']),2)

