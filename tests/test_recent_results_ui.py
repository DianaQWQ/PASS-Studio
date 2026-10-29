"""Acceptance checks for the overview's lightweight result browser."""
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import app.main as main
from app.proteomics import RunResult
from app.results_library import native_path


class RecentResultsUITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='proms-recent-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runs = patch.object(main, 'RUNS_DIR', self.root/'runs')
        self.runs.start()
        self.addCleanup(self.runs.stop)
        self.app = main.ProMSApp()
        self.app.withdraw()
        self.addCleanup(self.app.destroy)

    def source(self, name):
        folder = self.root/'runs'/name
        folder.mkdir(parents=True)
        png = folder/'graph.png'
        Image.new('RGB', (1200, 800), 'white').save(png)
        with (folder/'run_info.tsv').open('w', encoding='utf-8', newline='') as stream:
            writer=csv.writer(stream, delimiter='\t')
            writer.writerows([['key','value'],['status','complete'],['module','graph'],['dataset','protein']])
        return RunResult(folder, {'status':'complete'}, {'PNG':png}, '')

    def overview(self):
        self.app._show_page('overview')
        self.app.update()
        return self.app.recent_results_panel

    def test_overview_and_old_project_page_never_import_or_copy_legacy_results(self):
        source = self.source('legacy')
        before = {path.name:path.read_bytes() for path in source.run_dir.iterdir()}
        self.assertNotIn('history', self.app.nav_buttons)
        with patch.object(self.app.results_library, 'import_legacy') as importer:
            panel = self.overview()
            self.app._show_page('history')
            importer.assert_not_called()
        self.assertEqual(self.app.current_page, 'overview')
        self.assertFalse(panel.winfo_exists())  # Overview rebuild is safe.
        self.assertEqual(self.app.recent_results_panel.entries, {})
        self.assertFalse(self.app.results_library.root.exists())
        self.assertEqual(before, {path.name:path.read_bytes() for path in source.run_dir.iterdir()})
        self.assertIsNone(self.app.history_panel)

    def test_current_project_ten_most_recent_tasks_refresh_after_new_result(self):
        panel = self.overview()
        for i in range(12):
            self.app.record_result(self.source(f'run-{i}'), dataset='protein', title=f'任务{i}')
        self.app.record_result(self.source('another-project'), dataset='acetyl', title='另一项目', project='B')
        expected = self.app.results_library.list_tasks(project='默认项目')[:10]
        self.assertEqual(list(panel.entries), [entry['id'] for entry in expected])
        self.assertIn('共 12 项', panel.message_var.get())
        self.app.project_name_var.set('B')
        self.app._save_project()
        self.assertEqual(len(panel.entries), 1)
        self.assertEqual(panel.selected_entry['title'], '另一项目')
        self.app.project_name_var.set('empty')
        self.app._save_project()
        self.assertFalse(panel.entries)
        self.assertIsNone(panel.selected_entry)
        self.assertEqual(str(panel.folder_button.cget('state')), 'disabled')

    def test_preview_zoom_folder_and_missing_file_do_not_change_exports(self):
        entry=self.app.record_result(self.source('preview'), dataset='protein', title='PCA')
        image=native_path(entry['images'][0]); original=image.read_bytes()
        panel=self.overview()
        with patch.object(self.app, '_open_raw_path') as opener:
            panel.folder_button.invoke()
            opener.assert_called_once_with(native_path(entry['folder']))
        panel.preview_button.invoke()
        dialog=panel.preview_window
        self.app.update()
        self.assertIsNotNone(dialog.preview.image_path)
        dialog.preview.actual_size()
        self.assertAlmostEqual(dialog.preview.scale, 1.0)
        dialog.preview.zoom_in()
        self.assertGreater(dialog.preview.scale, 1.0)
        self.assertEqual(image.read_bytes(), original)
        image.unlink()
        dialog._select_image()
        self.assertIsNone(dialog.preview.image_path)
        panel.preview_button.invoke()
        self.assertFalse(dialog.winfo_exists())
        panel.preview_window.destroy()

    def test_advanced_window_reuse_explicit_import_and_busy_guard(self):
        result=self.source('old')
        panel=self.overview()
        advanced=self.app.show_advanced_results()
        window=self.app.history_dialog
        self.assertFalse(advanced.entries)
        self.assertIs(advanced, self.app.show_advanced_results())
        self.assertIs(self.app.history_dialog, window)
        self.app.running=True
        with patch.object(self.app.results_library, 'import_legacy') as importer:
            advanced.import_legacy()
            advanced.choose_legacy_root()
            importer.assert_not_called()
        self.app.running=False
        advanced.import_legacy()
        self.assertTrue(advanced.selected_entry['legacy'])
        self.assertEqual(advanced.preview.image_path, result.files['PNG'])
        self.app._close_advanced_results()
        self.assertIsNone(self.app.history_panel)
        self.assertFalse(window.winfo_exists())
        self.assertTrue(panel.winfo_exists())

    def test_one_figure_has_named_caption_and_three_format_buttons(self):
        source = self.source('three-formats')
        metrics = {'status':'complete', 'module':'graph_matrix', 'stage':'graph_matrix',
                   'kind':'pca', 'dataset':'protein'}
        with (source.run_dir / 'run_info.tsv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t')
            writer.writerow(('key','value'))
            writer.writerows(metrics.items())
        for extension in ('pdf','svg'):
            path = source.run_dir / ('graph.' + extension)
            path.write_bytes(extension.encode())
            source.files[extension.upper()] = path
        source = RunResult(source.run_dir, metrics, source.files, '')
        entry = self.app.record_result(source, dataset='protein', title='质控')
        panel = self.overview()
        panel.preview_button.invoke()
        dialog = panel.preview_window
        self.app.update()
        self.assertEqual(dialog.image_list.size(), 1)
        self.assertIn('PCA主成分图', dialog.image_list.get(0))
        self.assertIn('整体差异', dialog.caption_var.get())
        pdf = next(path for path in entry['images'] if path.endswith('.pdf'))
        with patch.object(self.app, '_open_raw_path') as opener:
            dialog.format_buttons['.pdf'].invoke()
            opener.assert_called_once_with(native_path(pdf))
        dialog.destroy()

    def test_changing_result_location_clears_overview_and_preserves_old_files(self):
        entry=self.app.record_result(self.source('old-location'), dataset='protein', title='旧任务')
        panel=self.overview(); image=native_path(entry['images'][0]); before=image.read_bytes()
        selected=self.root/'new-results'; selected.mkdir()
        with patch.object(main.filedialog, 'askdirectory', return_value=str(selected)):
            self.app.choose_results_root()
        self.assertFalse(panel.entries)
        self.assertEqual(str(panel.preview_button.cget('state')), 'disabled')
        self.assertEqual(image.read_bytes(), before)
        self.app.record_result(self.source('new-location'), dataset='protein', title='新任务')
        self.assertEqual(panel.selected_entry['title'], '新任务')

    def test_read_error_clears_stale_selection_and_overview_fits_minimum_size(self):
        self.app.record_result(self.source('error-case'), dataset='protein', title='图片')
        panel=self.overview()
        with patch.object(self.app.results_library, 'list_tasks', side_effect=OSError('unavailable')):
            panel.refresh()
        self.assertFalse(panel.entries)
        self.assertIsNone(panel.selected_entry)
        self.assertIn('读取失败', panel.message_var.get())
        self.assertEqual(str(panel.preview_button.cget('state')), 'disabled')
        self.app.geometry('1200x720'); self.app.deiconify(); self.app.update()
        for widget in (panel.task_tree, panel.preview_button, panel.folder_button, panel.advanced_button):
            self.assertTrue(widget.winfo_viewable())
            self.assertLessEqual(widget.winfo_rooty()+widget.winfo_height(),
                                 self.app.winfo_rooty()+self.app.winfo_height())


if __name__ == '__main__':
    unittest.main()
