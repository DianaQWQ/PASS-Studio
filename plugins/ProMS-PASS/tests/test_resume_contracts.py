import dataclasses
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from app import analysis_data, presets, david_analysis as david
from app.resume_store import Checkpoint, read_checkpoint
from app.proteomics import PipelineError, RunResult
import test_david_pair
import test_presets


class DatasetContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture(self, dataset):
        tables = analysis_data.TABLES[dataset]
        for name in {pair[0] for pair in tables.values()}:
            book = Workbook(write_only=True)
            for sheet in {pair[1] for pair in tables.values() if pair[0] == name}:
                tab = book.create_sheet(sheet); tab.append(['Protein accession', 'Gene name']); tab.append(['XP_1', 'g1'])
            tab = book.create_sheet('Peptide_quant'); tab.append(['extra detail'])
            book.save(self.root / name)
        return RunResult(self.root, {}, {}, '')

    def test_roundtrip_preserves_different_acetyl_matrix_and_qc_universes(self):
        result = analysis_data.publish(self.fixture('acetyl'), 'acetyl')
        self.assertEqual(analysis_data.table_for(result, 'acetyl', 'matrix')[1], 'All_Filtered')
        self.assertEqual(analysis_data.table_for(result, 'acetyl', 'qc')[1], 'Merged_Data')
        self.assertIn('数据接口说明', result.files)

    def test_legacy_adapter_does_not_write_original(self):
        result = self.fixture('protein'); before = list(self.root.iterdir())
        self.assertEqual(analysis_data.table_for(result, 'protein', 'up')[1], 'Up')
        self.assertEqual(list(self.root.iterdir()), before)

    def test_unknown_schema_and_changed_workbook_are_rejected(self):
        result = analysis_data.publish(self.fixture('protein'), 'protein')
        file = self.root / analysis_data.NAME; original = file.read_text(encoding='utf-8')
        data = json.loads(original); data['schema_version'] = 99
        file.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaisesRegex(PipelineError, '接口校验'): analysis_data.validate(result, 'protein')
        file.write_text(original, encoding='utf-8'); (self.root/'pro_DE.xlsx').write_bytes(b'changed')
        with self.assertRaisesRegex(PipelineError, '已改变'): analysis_data.validate(result, 'protein')

    def test_unsafe_asset_path_and_wrong_dataset_rejected(self):
        result = analysis_data.publish(self.fixture('protein'), 'protein')
        with self.assertRaises(PipelineError): analysis_data.validate(result, 'acetyl')
        file = self.root/analysis_data.NAME; data = json.loads(file.read_text(encoding='utf-8'))
        data['assets']['../outside.xlsx'] = 'x'; file.write_text(json.dumps(data), encoding='utf-8')
        with self.assertRaises(PipelineError): analysis_data.validate(result, 'protein')

    def test_publish_and_validate_supplemental_tables_backward_compatible(self):
        for dataset in ('protein', 'acetyl'):
            with self.subTest(dataset=dataset):
                folder = self.root / f'supp_{dataset}'; folder.mkdir()
                tables = analysis_data.TABLES[dataset]
                extras = analysis_data.SUPPLEMENTAL_TABLES[dataset]
                for name in {pair[0] for pair in (*tables.values(), *extras.values())}:
                    book = Workbook(write_only=True)
                    sheets = {pair[1] for pair in (*tables.values(), *extras.values()) if pair[0] == name}
                    for sheet in sheets:
                        tab = book.create_sheet(sheet)
                        headers = ['Protein accession' if dataset == 'protein' else 'ACE protein accession', 'Gene name']
                        if sheet == '未校正补充比较':
                            headers.append('原阈值判定')
                        tab.append(headers)
                        tab.append(['XP_1', 'g1', *(['上调'] if sheet == '未校正补充比较' else [])])
                    book.save(folder / name)
                result = analysis_data.publish(RunResult(folder, {}, {}, ''), dataset)
                contract = folder / analysis_data.NAME
                payload = json.loads(contract.read_text(encoding='utf-8'))
                self.assertEqual(payload['schema_version'], 1)
                self.assertEqual(set(payload['tables']), set(tables))
                self.assertEqual(set(payload['supplemental_tables']), set(extras))
                self.assertEqual(set(payload['supplemental_headers']), set(extras))
                # Legacy v1 manifests without supplemental_tables remain valid.
                legacy = {k: v for k, v in payload.items() if k not in {'supplemental_tables', 'supplemental_headers'}}
                contract.write_text(json.dumps(legacy, ensure_ascii=False), encoding='utf-8')
                analysis_data.validate(result, dataset)
                # Tampered supplemental_tables are rejected.
                bad = {**payload, 'supplemental_tables': {**payload['supplemental_tables'], 'case_specific': {'file': 'pro_DE.xlsx', 'sheet': 'Wrong'}}}
                contract.write_text(json.dumps(bad, ensure_ascii=False), encoding='utf-8')
                with self.assertRaisesRegex(PipelineError, '补充工作表'):
                    analysis_data.validate(result, dataset)


class DavidResumeTests(unittest.TestCase):
    def setUp(self):
        self.harness = test_david_pair.PairedDavidTests(); self.harness.setUp()
        self.addCleanup(self.harness.doCleanups)

    def partial(self):
        clients, create = self.harness.factory(fail_second=True)
        with patch.object(david, 'DavidSOAPClient', side_effect=create): result = self.harness.run_pair()
        self.assertEqual(result.metrics['status'], 'partial')
        return result

    def test_retry_only_failed_direction_and_preserve_old_result(self):
        old = self.partial(); before = (old.run_dir/'resume.json').read_bytes()
        clients, create = self.harness.factory()
        with patch.object(david, 'DavidSOAPClient', side_effect=create): new = self.harness.run_pair(resume_from=old.run_dir)
        self.assertEqual(len(clients), 1)
        foreground = [args[0] for method, args in clients[0].calls if method == 'addList' and args[-1] == 0]
        self.assertEqual(foreground, ['XP_3,XP_4'])
        self.assertEqual(new.metrics['status'], 'complete')
        self.assertEqual(new.metrics['up_result_dir'], old.metrics['up_result_dir'])
        self.assertNotEqual(new.run_dir, old.run_dir)
        self.assertEqual((old.run_dir/'resume.json').read_bytes(), before)
        self.assertNotIn('person@example.invalid', (new.run_dir/'resume.json').read_text(encoding='utf-8'))

    def test_changed_input_parameters_and_output_block_before_network(self):
        old = self.partial()
        with patch.object(david, 'DavidSOAPClient') as network:
            with self.assertRaisesRegex(PipelineError, '参数'): self.harness.run_pair(resume_from=old.run_dir, min_count=3)
            resultfile = Path(old.metrics['up_result_dir'])/'go_chart.csv'
            resultfile.write_text('tampered', encoding='utf-8')
            with self.assertRaisesRegex(PipelineError, '改变'): self.harness.run_pair(resume_from=old.run_dir)
            network.assert_not_called()

    def test_cancelled_pair_checkpoint_keeps_completed_first_direction(self):
        event = threading.Event(); clients, create = self.harness.factory()
        original_put = Checkpoint.put
        def put(checkpoint, key, result):
            original_put(checkpoint, key, result); event.set()
        with patch.object(Checkpoint, 'put', put), patch.object(david, 'DavidSOAPClient', side_effect=create):
            old = self.harness.run_pair(cancel_event=event)
        saved = read_checkpoint(old.run_dir, 'david-pair')
        self.assertEqual(set(saved['steps']), {'up'})
        clients, create = self.harness.factory()
        with patch.object(david, 'DavidSOAPClient', side_effect=create): new = self.harness.run_pair(resume_from=old.run_dir)
        self.assertEqual(new.metrics['status'], 'complete'); self.assertEqual(len(clients), 1)


class BatchResumeTests(unittest.TestCase):
    def setUp(self):
        self.harness = test_presets.PresetBatchTests(); self.harness.setUp()
        self.addCleanup(self.harness.doCleanups)
        self.preset = self.harness._preset('preprocess', 'volcano')
        self.items = [presets.BatchItem(label='test', protein_file=str(self.harness.protein))]

    def partial(self):
        with patch.object(presets, 'run_preprocess', return_value=self.harness._result('preprocess')), patch.object(presets, 'run_volcano', side_effect=PipelineError('failed')):
            return presets.run_batch(self.preset, self.items)

    def test_reuse_preprocess_and_only_rerun_failed_plot(self):
        old = self.partial()
        with patch.object(presets, 'run_preprocess') as prep, patch.object(presets, 'run_volcano', return_value=self.harness._result('volcano')) as plot:
            new = presets.run_batch(self.preset, self.items, resume_from=old.run_dir)
        prep.assert_not_called(); plot.assert_called_once(); self.assertEqual(new.status, 'complete')
        self.assertIn('复用', new.log)

    def test_changed_input_blocks_all_execution(self):
        old = self.partial(); self.harness.protein.write_bytes(b'changed')
        with patch.object(presets, 'run_preprocess') as prep, patch.object(presets, 'run_volcano') as plot:
            with self.assertRaisesRegex(PipelineError, '输入'): presets.run_batch(self.preset, self.items, resume_from=old.run_dir)
            prep.assert_not_called(); plot.assert_not_called()

    def test_checkpoint_saved_before_progress_callback_crash(self):
        def progress(value):
            if value.state == 'completed': raise RuntimeError('UI disconnected')
        with patch.object(presets, 'run_preprocess', return_value=self.harness._result('preprocess')):
            with self.assertRaisesRegex(RuntimeError, 'disconnected'): presets.run_batch(self.preset, self.items, progress=progress)
        checkpoint = next((self.harness.root/'runs').rglob('resume.json'))
        self.assertIn('1:preprocess', read_checkpoint(checkpoint, 'batch')['steps'])

    def test_engine_change_blocks_cached_steps(self):
        old = self.partial()
        with patch('app.resume_store.engine_signature', return_value='changed'):
            with self.assertRaisesRegex(PipelineError, '软件版本'): presets.run_batch(self.preset, self.items, resume_from=old.run_dir)
