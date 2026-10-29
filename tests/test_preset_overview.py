"""One-click overview links belong to the current selected-output task only."""
import csv
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import app.main as main
from app.presets import BatchItemResult, BatchResult, WorkflowPreset
from app.proteomics import RunResult
from app.results_library import ResultsLibrary


class PresetOverviewTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.runs_patch = patch.object(main, 'RUNS_DIR', self.root / 'software' / 'runs')
        self.runs_patch.start()
        self.addCleanup(self.runs_patch.stop)
        self.app = main.ProMSApp()
        self.app.withdraw()
        self.addCleanup(self.app.destroy)
        self.app.results_library = ResultsLibrary(self.root / 'selected-output')
        with patch('app.preset_ui.load_presets', return_value=[]):
            self.app._show_page('presets')
        self.panel = self.app.preset_panel
        self.panel._run_project = '运行项目'
        self.panel._run_preset = WorkflowPreset('报告测试', ('preprocess',), '', {}, {})
        self.panel._append_row({'label':'A', 'protein_file':'input.xlsx'})
        self.opened = []
        self.open_patch = patch.object(self.app, '_open_raw_path', side_effect=lambda path: self.opened.append(Path(path)))
        self.open_patch.start()
        self.addCleanup(self.open_patch.stop)

    def manifest(self, folder, values):
        with (folder / 'run_info.tsv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t')
            writer.writerow(('key','value'))
            writer.writerows(values.items())

    def payload(self, status='complete', *, has_results=True):
        library = self.app.results_library
        with library.execution_scope(project='运行项目', dataset='batch', title='一键报告测试') as scope:
            batch = Path(str(scope.run_root)) / 'batch-test'
            batch.mkdir()
            summary = batch / 'batch_results.csv'
            summary.write_text('label,status\nA,' + status + '\n', encoding='utf-8')
            self.manifest(batch, {'status':status, 'stage':'batch', 'module':'batch'})
            stages = {}
            if has_results:
                folder = Path(str(scope.run_root)) / 'preprocess-test'
                folder.mkdir()
                table = folder / 'pro_DE.xlsx'
                table.write_bytes(b'test workbook')
                metrics = {'status':'complete', 'stage':'preprocess', 'dataset':'protein'}
                self.manifest(folder, metrics)
                stages['preprocess'] = RunResult(folder, metrics, {'差异分析表':table}, '')
        payload = BatchResult(batch, status, (
            BatchItemResult(1, 'A', 'complete' if status == 'complete' else 'failed', stages),
        ), summary, 'test batch log')
        return payload, Path(str(scope.folder))

    def finish(self, payload):
        self.app.running = True
        self.app.cancel_event = threading.Event()
        self.panel._finish(payload)
        self.app.update_idletasks()

    def test_overview_is_in_current_output_and_opens_exact_local_report(self):
        self.assertEqual(str(self.panel.open_overview_button.cget('state')), 'disabled')
        self.assertFalse(self.panel.auto_open_overview_var.get())
        payload, folder = self.payload()
        self.finish(payload)
        report = folder / '结果说明.html'
        self.assertTrue(report.is_file())
        self.assertTrue(report.is_relative_to(self.app.results_library.root))
        self.assertEqual(Path(self.panel._batch_overview_path()), report)
        self.assertEqual(str(self.panel.open_overview_button.cget('state')), 'normal')
        self.assertFalse(list((self.root / 'software').rglob('*.html')))
        self.assertEqual(self.opened, [])
        self.panel.open_overview_button.invoke()
        self.assertEqual(self.opened, [report])
        self.assertIn('结果网页已保存', self.panel.status_var.get())

    def test_partial_cancelled_and_failed_batches_keep_truthful_report(self):
        labels = {'partial':'部分完成', 'cancelled':'已取消', 'failed':'失败'}
        for status in labels:
            with self.subTest(status=status):
                payload, folder = self.payload(status, has_results=status != 'failed')
                self.finish(payload)
                report = folder / '结果说明.html'
                self.assertEqual(Path(self.panel._batch_overview_path()), report)
                self.assertIn(labels[status], report.read_text(encoding='utf-8'))
                self.assertEqual(str(self.panel.open_overview_button.cget('state')), 'normal')
                self.assertEqual(self.panel.batch_entry['status'], status)

    def test_auto_open_is_optional_and_runs_on_ui_thread(self):
        self.panel.auto_open_overview_var.set(True)
        payload, folder = self.payload()
        threads = []
        with patch.object(self.app, '_open_raw_path', side_effect=lambda path: threads.append((threading.get_ident(),Path(path)))):
            self.finish(payload)
        self.assertEqual(threads, [(threading.get_ident(), folder / '结果说明.html')])

    def test_configuration_scrolls_without_hiding_result_controls(self):
        self.app.geometry('1240x870+0+0')
        self.app.deiconify()
        self.app.update()
        canvas = self.panel.content_canvas
        self.assertGreater(self.panel.content_frame.winfo_height(), canvas.winfo_height())
        button = self.panel.open_overview_button
        root_bottom = self.app.winfo_rooty() + self.app.winfo_height()
        self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), root_bottom)
        canvas.yview_moveto(1.0)
        self.app.update_idletasks()
        table = self.panel.table
        self.assertLess(table.winfo_rooty(), canvas.winfo_rooty() + canvas.winfo_height())
        self.assertGreater(canvas.yview()[0], 0)

    def test_cancel_and_close_does_not_launch_overview(self):
        self.panel.auto_open_overview_var.set(True)
        self.app.close_after_cancel = True
        payload, _ = self.payload('cancelled')
        with patch.object(self.app, 'destroy') as close:
            self.finish(payload)
            close.assert_called_once_with()
        self.assertEqual(self.opened, [])
        self.app.close_after_cancel = False

    def test_missing_report_disables_button_without_opening_other_tasks(self):
        first, first_folder = self.payload()
        self.finish(first)
        second, second_folder = self.payload()
        self.finish(second)
        self.assertNotEqual(first_folder, second_folder)
        (second_folder / '结果说明.html').unlink()
        self.panel.open_overview_button.invoke()
        self.assertEqual(self.opened, [])
        self.assertTrue((first_folder / '结果说明.html').is_file())
        self.assertEqual(str(self.panel.open_overview_button.cget('state')), 'disabled')
        self.assertIn('缺失', self.panel.status_var.get())

    def test_registration_failure_preserves_calculations_without_stale_link(self):
        previous, _ = self.payload()
        self.finish(previous)
        current, folder = self.payload('partial')
        with patch.object(self.app, 'record_results', return_value=None):
            self.finish(current)
        self.assertIsNone(self.panel.batch_entry)
        self.assertEqual(str(self.panel.open_overview_button.cget('state')), 'disabled')
        self.assertTrue(current.summary_file.is_file())
        self.assertTrue((folder / '完整结果' / 'preprocess-test' / 'pro_DE.xlsx').is_file())

    def test_start_and_startup_error_clear_previous_overview_link(self):
        previous, _ = self.payload()
        self.finish(previous)
        for key, variable in self.panel.stage_vars.items():
            variable.set(key == 'preprocess')
        with patch('app.preset_ui.threading.Thread') as worker:
            self.panel._start()
            worker.assert_called_once()
        self.assertIsNone(self.panel.batch_entry)
        self.assertEqual(str(self.panel.open_overview_button.cget('state')), 'disabled')
        self.panel._finish_error(RuntimeError('startup test failure'))
        self.assertIsNone(self.panel._batch_overview_path())
        self.assertFalse(self.app.running)


if __name__ == '__main__':
    unittest.main()
