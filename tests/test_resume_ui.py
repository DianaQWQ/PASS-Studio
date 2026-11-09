import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import main, presets, david_analysis as david
from app.resume_store import read_checkpoint
import test_david_pair


class ResumeUITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        with patch.object(main,'RUNS_DIR',self.root/'runs'):
            self.app=main.ProMSApp();self.app.withdraw()
        self.addCleanup(self.app.destroy)

    def test_david_resume_restores_saved_settings_and_retains_current_email(self):
        self.app._show_page('david'); panel=self.app.david_panel
        contact=panel.email_var.get()
        config={'source_dir':str(self.root),'dataset':'protein','species':'Siniperca chuatsi',
                'ease_threshold':0.5,'min_count':3,'prepare_only':False,'id_type':'REFSEQ_PROTEIN',
                'background_mode':'source','background_file':'','loc_policy':'keep'}
        with patch('app.david_ui.filedialog.askopenfilename',return_value='resume.json'),patch('app.resume_store.read_checkpoint',return_value={'config':config}),patch.object(panel,'_start') as start:
            panel.resume_button.invoke()
            start.assert_called_once_with(False,'resume.json')
        self.assertEqual(panel.direction_var.get(),'上下调一起')
        self.assertEqual(panel.source_var.get(),str(self.root))
        self.assertEqual(panel.email_var.get(),contact)
        self.assertEqual(panel.count_var.get(),'3')

    def test_batch_resume_restores_rows_and_exact_preset(self):
        self.app._show_page('presets'); panel=self.app.preset_panel
        preset=presets.WorkflowPreset('恢复测试',('volcano',),'',{}, {'title':'old'})
        item=presets.BatchItem('A',preprocess_dir=str(self.root))
        config={'preset':dataclasses.asdict(preset),'items':[dataclasses.asdict(item)]}
        with patch('app.resume_store.unfinished_batches',return_value=[{'path':'resume.json'}]),patch('app.resume_store.read_checkpoint',return_value={'config':config}),patch.object(panel,'_start') as start:
            panel.resume_button.invoke()
            start.assert_called_once_with('resume.json',preset)
        self.assertEqual(panel.count_var.get(),'共 1 组')
        self.assertEqual(next(iter(panel.rows.values()))['preprocess_dir'],str(self.root))
        self.assertTrue(panel.stage_vars['volcano'].get())


class BatchDavidResumeTests(unittest.TestCase):
    def test_partial_david_inside_batch_reuses_successful_direction(self):
        harness=test_david_pair.PairedDavidTests();harness.setUp();self.addCleanup(harness.doCleanups)
        preset=presets.WorkflowPreset('paired',('david_enrichment',),'',{}, {},david_settings={
            'dataset':'protein','direction':'both','species':'Siniperca chuatsi',
            'id_type':'REFSEQ_PROTEIN','background_mode':'source'})
        items=[presets.BatchItem('A',preprocess_dir=str(harness.source))]
        clients,create=harness.factory(fail_second=True)
        with patch.object(david,'DavidSOAPClient',side_effect=create):
            old=presets.run_batch(preset,items,david_email='person@example.invalid')
        self.assertEqual(old.status,'partial')
        saved=read_checkpoint(old.run_dir,'batch');self.assertIn('1:david_enrichment',saved['partial'])
        clients,create=harness.factory()
        with patch.object(david,'DavidSOAPClient',side_effect=create):
            new=presets.run_batch(preset,items,david_email='person@example.invalid',resume_from=old.run_dir)
        self.assertEqual(new.status,'complete',new.log);self.assertEqual(len(clients),1)
        self.assertEqual([args[0] for method,args in clients[0].calls if method=='addList' and args[-1]==0],['XP_3,XP_4'])
