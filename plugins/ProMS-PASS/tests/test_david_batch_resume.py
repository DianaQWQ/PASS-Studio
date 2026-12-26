import json
import unittest
from unittest.mock import patch
from openpyxl import Workbook
from app import presets, david_analysis as david
from app.resume_store import read_checkpoint
import test_david_pair


class BatchDavidResumeTests(unittest.TestCase):
    def test_explicit_background_sheet_and_column_reach_both_directions(self):
        harness = test_david_pair.PairedDavidTests()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        background = harness.root / 'background.xlsx'
        workbook = Workbook()
        workbook.active.append(['unused first sheet'])
        sheet = workbook.create_sheet('自定义背景')
        sheet.append(['备注行'])
        sheet.append(['编号', '编号'])
        for i in range(1, 6):
            sheet.append(['XP_999', f'XP_{i}.1'])
        sheet.append(['XP_999', None])
        workbook.save(background)
        before = background.read_bytes()
        selection = {'sheet': '自定义背景', 'header_row': 2, 'has_header': True,
                     'column': 1, 'column_header': '2: 编号'}
        settings = {'dataset': 'protein', 'direction': 'both', 'species': 'Siniperca chuatsi',
                    'id_type': 'REFSEQ_PROTEIN', 'background_mode': 'file',
                    'background_file': str(background), 'background_import': json.dumps(selection)}
        preset = presets.WorkflowPreset('paired', ('david_enrichment',), '', {}, {}, david_settings=settings)
        rows = [presets.BatchItem('A', preprocess_dir=str(harness.source))]
        clients, create = harness.factory()
        with patch.object(david, 'DavidSOAPClient', side_effect=create):
            result = presets.run_batch(preset, rows, david_email='person@example.invalid')
        self.assertEqual(result.status, 'complete', result.log)
        self.assertEqual(
            [[args[0] for method, args in client.calls if method == 'addList' and args[-1] == 1]
             for client in clients],
            [['XP_1,XP_2,XP_3,XP_4,XP_5']] * 2,
        )
        self.assertEqual(background.read_bytes(), before)
        saved = json.loads((result.run_dir / 'preset.json').read_text(encoding='utf-8'))
        self.assertEqual(json.loads(saved['david_settings']['background_import']), selection)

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
