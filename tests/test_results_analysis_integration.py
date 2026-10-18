"""Annotation/DAVID local results participate in the persistent library."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import app.main as main
from app.proteomics import RunResult


class AnalysisHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='analysis-history-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        patcher = patch.object(main, 'RUNS_DIR', self.root / 'runs')
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = main.ProMSApp()
        self.app.withdraw()
        self.addCleanup(self.app.destroy)

    def result(self, stage):
        folder = self.root / 'runs' / stage
        folder.mkdir(parents=True)
        output = folder / 'result.csv'
        output.write_text('gene_id\n101\n', encoding='utf-8')
        return RunResult(folder, {'status': 'complete', 'dataset': 'protein'}, {'结果 CSV': output}, 'complete')

    def complete(self):
        deadline = time.monotonic() + 3
        while self.app.running and time.monotonic() < deadline:
            self.app.update()
            time.sleep(.01)
        self.app.update()
        self.assertFalse(self.app.running)

    def test_annotation_completion_keeps_project_snapshot_and_original_file(self):
        result = self.result('annotation')
        self.app.project_name_var.set('项目甲')
        self.app._show_page('annotation')
        panel = self.app.annotation_panel
        panel.runner = lambda *args: result
        panel.source_var.set(str(result.run_dir))
        panel.species_var.set('Siniperca chuatsi')
        panel.taxonomy_var.set('119488')
        panel._start()
        self.app.project_name_var.set('之后的输入')
        self.complete()
        tasks = self.app.results_library.list_tasks(project='项目甲')
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['dataset'], 'protein')
        self.assertEqual(result.files['结果 CSV'].read_text(encoding='utf-8'), 'gene_id\n101\n')
        self.assertEqual(str(self.app.project_name_entry['state']), 'normal')

    def test_david_prepare_only_is_archived_without_online_request(self):
        result = self.result('david')
        self.app.project_name_var.set('项目乙')
        self.app._show_page('david')
        panel = self.app.david_panel
        panel.runner = lambda *args, **kwargs: result
        panel.source_var.set(str(result.run_dir))
        panel.species_var.set('Siniperca chuatsi')
        panel._start(prepare_only=True)
        self.complete()
        tasks = self.app.results_library.list_tasks(project='项目乙')
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]['title'], 'DAVID 基因列表')
        self.assertEqual(str(self.app.project_name_entry['state']), 'normal')


if __name__ == '__main__':
    unittest.main()
