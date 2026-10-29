"""Figure identification, readable exports, repeat registration and relocation."""
import csv
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.result_figures import figure_catalog, describe_metrics, write_figure_report
from app.results_library import ResultsLibrary
from app.proteomics import RunResult


class ResultFigureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.library = ResultsLibrary(self.root / 'selected')

    def result(self, root, name, kind='pca', *, direction=''):
        folder = Path(str(root)) / name
        folder.mkdir(parents=True)
        metrics = {'status': 'complete', 'stage': 'graph_matrix', 'module': 'graph_matrix',
                   'kind': kind, 'dataset': 'protein', 'direction': direction,
                   'case_group': 'SCRaV', 'control_group': 'Con'}
        with (folder / 'run_info.tsv').open('w', encoding='utf-8', newline='') as stream:
            writer = csv.writer(stream, delimiter='\t')
            writer.writerow(('key','value'))
            writer.writerows(metrics.items())
        files = {}
        for extension in ('png', 'pdf', 'svg'):
            path = folder / ('graph.' + extension)
            path.write_bytes((kind + '-' + extension).encode())
            files[extension.upper()] = path
        return RunResult(folder, metrics, files, '')

    def entry(self, results):
        return {'folder': str(self.root), 'title': '批量任务', 'dataset': 'protein',
                'project': 'A', 'status': 'complete', 'legacy': False,
                'images': [str(path) for result in results for path in result.files.values()],
                'records': [{'source_dir': str(result.run_dir), 'label': 'graph_matrix',
                             'metrics': result.metrics, 'files': []} for result in results],
                'warnings': [], 'source_dirs': [str(result.run_dir) for result in results]}

    def test_seven_figures_are_not_twenty_one_unlabelled_files(self):
        results = [self.result(self.root, key, key) for key in
                   ('pca','pearson','rsd','volcano','heatmap_six','heatmap_mean','summary_bar')]
        entry = self.entry(results)
        before = {str(path): path.read_bytes() for result in results for path in result.run_dir.iterdir()}
        figures = figure_catalog(entry)
        self.assertEqual(len(figures), 7)
        self.assertEqual(sum(len(item['files']) for item in figures), 21)
        names = [item['title'] for item in figures]
        self.assertIn('蛋白组 · PCA主成分图', names)
        self.assertIn('蛋白组 · 差异热图_六样本', names)
        self.assertIn('蛋白组 · 差异热图_组均值', names)
        self.assertTrue(all(item['description'] and item['comparison'] == 'SCRaV / Con' for item in figures))
        self.assertEqual(before, {path: Path(path).read_bytes() for path in before})

    def test_nested_up_down_enrichment_is_kept_separate(self):
        results = [self.result(self.root / 'paired', direction, 'go', direction=direction)
                   for direction in ('up', 'down')]
        entry = self.entry(results)
        entry['records'] = [{'source_dir': str(self.root / 'paired'), 'label': '富集',
                             'metrics': {'module':'go_bubble', 'direction':'both'}, 'files': []}]
        figures = figure_catalog(entry)
        self.assertEqual([item['direction'] for item in figures], ['上调','下调'])
        self.assertTrue(all('GO富集气泡图' in item['title'] for item in figures))

    def test_catalog_and_native_special_stage_names_are_identifiable(self):
        from app.graphs import catalog
        for spec in catalog():
            if spec.key == 'site_count':
                continue  # This module produces tables, not a figure.
            with self.subTest(module_key=spec.key):
                self.assertIsNotNone(describe_metrics({'module_key': spec.key}))
        for stage, expected in (('custom_volcano','volcano'),
                                ('david-go-import-and-plot','go_bubble'),
                                ('david-kegg-import-and-plot','kegg_bubble')):
            with self.subTest(stage=stage):
                figure = describe_metrics({'stage':stage, 'dataset':'acetyl', 'direction':'down'})
                self.assertEqual(figure['kind'], expected)
                self.assertEqual(figure['dataset'], 'acetyl')
                self.assertEqual(figure['direction'], '下调')

    def test_new_direct_output_uses_chinese_folder_and_keeps_technical_hashes(self):
        with self.library.execution_scope(project='A', dataset='protein', title='输出验证') as scope:
            result = self.result(scope.run_root, 'graph-protein-pca-001')
            hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in result.run_dir.iterdir()}
        entry = self.library.list_tasks()[0]
        expected = Path(entry['folder']) / '图表' / '蛋白组_PCA主成分图'
        self.assertEqual({Path(path).parent for path in entry['images']}, {expected})
        self.assertEqual({Path(path).name for path in entry['images']},
                         {'蛋白组_PCA主成分图.png','蛋白组_PCA主成分图.pdf','蛋白组_PCA主成分图.svg'})
        self.assertEqual(hashes, {path: hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in hashes})
        self.assertTrue((Path(entry['folder']) / '图表清单.csv').is_file())
        first_files = sorted(str(path) for path in expected.iterdir())
        self.library.archive_result(result, project='A', dataset='protein', title='输出验证')
        self.assertEqual(first_files, sorted(str(path) for path in expected.iterdir()))
        self.assertEqual(len(list(expected.parent.iterdir())), 1)
        html = (Path(entry['folder']) / '结果说明.html').read_text(encoding='utf-8')
        self.assertIn('1 张图', html)
        self.assertIn('3 个格式文件', html)

    def test_modified_display_copy_is_preserved_on_later_registration(self):
        with self.library.execution_scope(project='A', dataset='protein', title='保护已有图') as scope:
            result = self.result(scope.run_root, 'pca')
        first = self.library.list_tasks()[0]
        edited = Path(first['figures'][0]['files']['.png'])
        edited.write_bytes(b'user-edited-image')
        updated = self.library.archive_result(result, project='A', dataset='protein', title='保护已有图')
        self.assertEqual(edited.read_bytes(), b'user-edited-image')
        self.assertNotEqual(updated['figures'][0]['files']['.png'], str(edited))
        self.assertEqual(Path(updated['figures'][0]['files']['.png']).read_bytes(), result.files['PNG'].read_bytes())

    def test_catalog_paths_relocate_with_complete_library(self):
        with self.library.execution_scope(project='A', dataset='protein', title='迁移') as scope:
            self.result(scope.run_root, 'pca')
        moved = self.root / 'moved'
        shutil.copytree(self.library.root, moved)
        entry = ResultsLibrary(moved).list_tasks()[0]
        figures = figure_catalog(entry)
        self.assertEqual(len(figures), 1)
        self.assertTrue(all(Path(value).is_relative_to(moved) and Path(value).is_file()
                            for value in figures[0]['files'].values()))

    def test_unknown_or_missing_images_are_not_guessed_or_rewritten(self):
        result = self.result(self.root, 'unknown')
        result.metrics.clear()
        (result.run_dir / 'run_info.tsv').unlink()
        entry = self.entry([result])
        entry['figures'] = [None]
        figures = figure_catalog(entry)
        self.assertEqual(figures[0]['category'], '其他图形')
        self.assertIn('缺少明确', figures[0]['description'])
        result.files['PNG'].unlink()
        self.assertEqual(len(figure_catalog(entry)), 1)

    def test_labels_are_escaped_and_legacy_links_remain_absolute(self):
        result = self.result(self.root, 'legacy')
        entry = self.entry([result])
        entry.update(title='<script>alert(1)</script>', legacy=True)
        target = self.root / 'report.html'
        write_figure_report(entry, target)
        page = target.read_text(encoding='utf-8')
        self.assertNotIn('<script>', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn(result.files['PNG'].as_uri(), page)
        result.metrics.clear()
        (result.run_dir / 'run_info.tsv').unlink()
        entry['records'][0]['label'] = '=1+1'
        write_figure_report(entry, target)
        with (target.parent / '图表清单.csv').open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[1][0], "'=1+1")


if __name__ == '__main__':
    unittest.main()
