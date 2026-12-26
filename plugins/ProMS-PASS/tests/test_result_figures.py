"""Figure identification, readable exports, repeat registration and relocation."""
import csv
import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

from app.result_figures import current_figure_report, figure_catalog, describe_metrics, write_figure_report
from app.results_library import ResultsLibrary
from app.proteomics import RunResult


class ResultFigureTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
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

    def test_direct_report_distinguishes_david_results_and_each_plot_table(self):
        worksheets = {}
        plots = {}
        with self.library.execution_scope(project='A', dataset='protein', title='富集报告') as scope:
            for name, direction in (('富集汇总', 'both'), ('上调', 'up'), ('下调', 'down')):
                run = scope.run_root / '比较 1' / '富集结果' / name
                run.mkdir(parents=True)
                (run / 'run_info.tsv').write_text(
                    f'key\tvalue\nstage\tdavid-enrichment\nstatus\tcomplete\ndataset\tprotein\n'
                    f'comparison\t比较 1\ndirection\t{direction}\n', encoding='utf-8')
                workbook = run / 'DAVID_results.xlsx'
                workbook.write_bytes(b'david-result')
                worksheets[name] = workbook
            for kind in ('GO', 'KEGG'):
                for name, direction in (('上调', 'up'), ('下调', 'down')):
                    result = self.result(scope.run_root / kind, name, kind.lower(), direction=direction)
                    run = result.run_dir
                    (run / 'source').mkdir()
                    (run / 'source' / 'DAVID_results.xlsx').write_bytes(b'david-input')
                    first = run / 'plot_data.csv'
                    second = run / 'enrichment_all.csv'
                    first.write_text('term,fold\nshown,2\n', encoding='utf-8')
                    second.write_text('term,fold\nshown,2\nfiltered,1\n', encoding='utf-8')
                    plots[(kind, name)] = (first, second)
        folder = scope.folder
        page = (folder / '结果说明.html').read_text(encoding='utf-8')
        charts, downloads = page.split('<div id="data" data-view', 1)
        self.assertNotIn('（CSV）</a>', charts)
        self.assertNotIn('>XLSX</span>', charts)
        self.assertNotIn('<figure ', downloads)
        self.assertEqual(downloads.count('>XLSX</span>'), 3)
        self.assertNotIn('/source/DAVID_results.xlsx', downloads)
        for name, workbook in worksheets.items():
            url = quote(workbook.relative_to(folder).as_posix())
            label = ('DAVID GO/KEGG 富集汇总（上下调）' if name == '富集汇总'
                     else f'{name} · DAVID GO/KEGG 富集结果及成员基因')
            filename = f'比较 1_蛋白组_{label.replace(" · ", "_").replace("GO/KEGG", "GO与KEGG")}.xlsx'
            exported = folder / '报告表格' / filename
            download_url = quote(exported.relative_to(folder).as_posix())
            self.assertIn(f'data-source="{url}" href="{download_url}">下载比较 1 · 蛋白组 · {label}</a>', downloads)
            self.assertEqual(exported.read_bytes(), workbook.read_bytes())
        cards = charts.split('<figure ')[1:]
        self.assertEqual(len(cards), len(plots))
        for (kind, direction), paths in plots.items():
            title = f'蛋白组 · {direction} · {kind}富集气泡图'
            card = next(card for card in cards if f'<h3>{title}</h3>' in card)
            data_id, = re.findall(r'href="#(data-chart-\d+)">查看本图数据</a>', card)
            chart_id = data_id.removeprefix('data-')
            self.assertIn(f'id="{chart_id}"', card)
            row = downloads.split(f'id="{data_id}"', 1)[1].split('</article>', 1)[0]
            self.assertIn(f'<strong>{title}</strong>', row)
            self.assertIn(f'href="#{chart_id}">返回图表</a>', row)
            for path, label in zip(paths, ('图中条目', '筛选前条目')):
                url = quote(path.relative_to(folder).as_posix())
                filename = f'SCRaV vs Con_蛋白组_{direction}_{kind}富集气泡图_{label}.csv'
                exported = folder / '报告表格' / filename
                download_url = quote(exported.relative_to(folder).as_posix())
                self.assertIn(f'data-source="{url}" href="{download_url}">{kind} · {direction} · {label}（CSV）</a>', row)
                self.assertEqual(exported.read_bytes(), path.read_bytes())

    def test_open_overview_uses_current_template_for_existing_task(self):
        from unittest.mock import patch
        from app.desktop_api import DesktopState
        from app.overview_report import TEMPLATE_META

        with self.library.execution_scope(project='A', dataset='protein', title='已有报告') as scope:
            result = self.result(scope.run_root, 'pca')
            table = result.run_dir / 'plot_data.csv'
            table.write_text('sample,PC1\nA,1\n', encoding='utf-8')
        report = scope.folder / '结果说明.html'
        task = self.library.list_tasks()[0]
        self.assertEqual(current_figure_report(task), report)
        old_template = '<meta name="proms-report-template-version" content="1">'
        original = report.read_text(encoding='utf-8').replace(TEMPLATE_META, old_template)
        report.write_text(original, encoding='utf-8')
        old_view = scope.folder / '结果说明（图表数据）.html'
        old_view.write_text(original.replace('content="1"', 'content="2"'), encoding='utf-8')
        old_view_bytes = old_view.read_bytes()
        reader_view = scope.folder / '结果说明（图表浏览）.html'
        reader_view.write_text(original.replace('content="1"', 'content="3"'), encoding='utf-8')
        catalog = scope.folder / '图表清单.csv'
        catalog_bytes = catalog.read_bytes()

        state = DesktopState(self.root / 'preferences.json')
        state.settings.update(project='A', results_root=str(self.library.root))
        self.assertTrue(state.tasks()[0]['has_overview'])
        with patch('app.desktop_api.os.startfile', create=True) as open_browser:
            state.open_result({'task': task['id'], 'kind': 'overview'})
        opened, = open_browser.call_args.args
        self.assertEqual(opened, scope.folder / '结果说明（图表浏览 2）.html')
        self.assertEqual(current_figure_report(task), opened)
        self.assertEqual(report.read_text(encoding='utf-8'), original)
        self.assertEqual(old_view.read_bytes(), old_view_bytes)
        self.assertIn('proms-report-template-version" content="3"', reader_view.read_text(encoding='utf-8'))
        self.assertEqual(catalog.read_bytes(), catalog_bytes)
        page = opened.read_text(encoding='utf-8')
        url = quote(table.relative_to(scope.folder).as_posix())
        self.assertIn(TEMPLATE_META, page)
        self.assertIn(f'data-source="{url}"', page)
        self.assertIn('>PCA · 样本坐标（CSV）</a>', page)
        self.assertEqual(len(list((scope.folder / '报告表格').glob('*.csv'))), 1)
        renamed = opened.rename(scope.folder / '结果说明（图表浏览 3）.html')
        self.assertEqual(current_figure_report(task), renamed)
        self.assertFalse(opened.exists())

    def test_archived_plot_links_target_copied_tables_from_the_same_direction(self):
        root = self.root / 'paired'
        files = {}
        for direction in ('Up', 'Down'):
            result = self.result(root, direction, 'go', direction=direction)
            files.update({f'{direction} · {label}': path for label, path in result.files.items()})
            # Only the up-regulated plot has a registered table.
            if direction == 'Up':
                table = result.run_dir / 'plot_data.csv'
                table.write_text('term,fold\nup,2\n', encoding='utf-8')
                files['Up · 绘图数据'] = table
        paired = RunResult(root, {'module': 'go_bubble', 'direction': 'both', 'dataset': 'protein'}, files, '')
        task = self.library.archive_result(paired, project='A', dataset='protein', title='成对富集图')
        folder = Path(task['folder'])
        archived = next(Path(item['path']) for item in task['records'][0]['files']
                        if item['label'] == 'Up · 绘图数据')
        self.assertEqual(archived.read_bytes(), table.read_bytes())
        self.assertNotEqual(archived.name, table.name)
        page = (folder / '结果说明.html').read_text(encoding='utf-8')
        cards = page.split('<figure ')[1:]
        up = next(card for card in cards if '<h3>蛋白组 · 上调 · GO富集气泡图</h3>' in card)
        down = next(card for card in cards if '<h3>蛋白组 · 下调 · GO富集气泡图</h3>' in card)
        url = quote(archived.relative_to(folder).as_posix())
        up_card = up.partition('</figure>')[0]
        data_id, = re.findall(r'href="#(data-chart-\d+)">查看本图数据</a>', up_card)
        row = page.split(f'id="{data_id}"', 1)[1].split('</article>', 1)[0]
        self.assertIn(f'data-source="{url}"', row)
        self.assertIn('>GO · 上调 · 图中条目（CSV）</a>', row)
        exported, = (folder / '报告表格').glob('*.csv')
        self.assertEqual(exported.read_bytes(), archived.read_bytes())
        self.assertNotIn('查看本图数据', down.partition('</figure>')[0])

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

    def test_custom_gene_set_names_are_preserved_in_figure_metadata(self):
        for name in ('Mid_Down', '两组交集', 'Up'):
            figure = describe_metrics({'dataset': '自定义基因集', 'kind': 'go', 'direction': name})
            self.assertEqual(figure['direction'], name)
            self.assertIn(name, figure['title'])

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
        for label in ('查看 PNG 原图', '下载 PDF', '下载 SVG'):
            self.assertIn(label, html)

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
        self.assertEqual(page.count('<script>'), 1)
        self.assertNotIn('<script>alert(1)</script>', page)
        self.assertIn('&lt;script&gt;', page)
        self.assertIn(result.files['PNG'].as_uri(), page)
        result.metrics.clear()
        (result.run_dir / 'run_info.tsv').unlink()
        entry['records'][0]['label'] = '=1+1'
        write_figure_report(entry, target)
        with (target.parent / '图表清单.csv').open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[1][0], "'=1+1")

    def test_counts_table_renders_stacked_sources_and_preserves_legacy_layout(self):
        from app.overview_report import counts_table

        legacy = counts_table([{
            'label': '旧版比较',
            'metrics': {'stage': 'preprocess', 'kept_rows': '100', 'up_rows': '10', 'down_rows': '20',
                        'up_fc': '1.5', 'down_fc': '0.667', 'p_threshold': '0.05'},
        }])
        self.assertIn('纳入筛选', legacy)
        self.assertNotIn('组特异', legacy)

        pro_only = counts_table([{
            'label': '蛋白比较',
            'metrics': {'stage': 'preprocess', 'case_group': 'SCRaV', 'control_group': 'Con',
                        'kept_rows': '5543', 'up_rows': '97', 'down_rows': '364',
                        'case_specific_rows': '46', 'control_specific_rows': '182',
                        'final_up_rows': '143', 'final_down_rows': '546',
                        'up_fc': '1.5', 'down_fc': '0.667', 'p_threshold': '0.05'},
        }])
        self.assertIn('组特异（实验 / 对照）', pro_only)
        self.assertNotIn('未校正补充', pro_only)
        self.assertIn('<strong>143</strong>', pro_only)
        self.assertIn('<strong>546</strong>', pro_only)

        ace_dir = str(self.root / 'ace-run')
        joint = counts_table([
            {
                'label': '蛋白组',
                'metrics': {'stage': 'preprocess', 'case_group': 'SCRaV', 'control_group': 'Con',
                            'kept_rows': '5543', 'up_rows': '97', 'down_rows': '364',
                            'case_specific_rows': '46', 'control_specific_rows': '182',
                            'final_up_rows': '143', 'final_down_rows': '546'},
            },
            {
                'label': '乙酰化组', 'source_dir': ace_dir,
                'metrics': {'stage': 'acetyl', 'kept_rows': '2043', 'up_rows': '11', 'down_rows': '1659',
                            'case_specific_rows': '127', 'control_specific_rows': '985',
                            'uncorrected_rows': '147'},
            },
            {
                'label': '乙酰化柱图',
                'metrics': {'stage': 'summary_bar', 'source_run_dir': ace_dir,
                            'uncorrected_up_rows': '11', 'uncorrected_down_rows': '76',
                            'final_up_rows': '149', 'final_down_rows': '2720'},
            },
        ])
        self.assertIn('未校正补充（上 / 下）', joint)
        self.assertIn('<strong>149</strong>', joint)
        self.assertIn('<strong>2,720</strong>', joint)
        self.assertIn('11</span> / <span class="down">76', joint)
        self.assertIn('上调 FC ≥ 1.5，下调 FC ≤ 0.667，P &lt; 0.05', joint)


if __name__ == '__main__':
    unittest.main()
