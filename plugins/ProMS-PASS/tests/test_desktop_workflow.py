"""Data inspection, reproducible drafts and runtime boundaries for the desktop."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from openpyxl import Workbook

from app.desktop_api import DesktopState
from app.desktop_tables import TableStore, sample_preview
from app.desktop_workspace import recipe, save_preset, load_preset
from app.desktop_runtime import probe_runtime, R_PACKAGES
from app.proteomics import CONFIG_DIR, PipelineError, RunResult, read_settings, find_rscript


class DesktopWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='proms-workflow-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.environment = patch.dict(os.environ)
        self.environment.start(); self.addCleanup(self.environment.stop)
        self.state = DesktopState(self.root / 'settings.json')
        self.state.settings = {'project':'测试项目', 'results_root':str(self.root / 'results'), 'rscript':''}
        self.analysis = read_settings(CONFIG_DIR / 'analysis-defaults.csv')
        self.columns = [f'LFQ intensity {g}_{n}' for g in ('SCRaV','Con') for n in (1,2,3)]
        self.input = self.root / 'input.xlsx'
        book = Workbook(write_only=True); sheet = book.create_sheet('Quantification')
        sheet.append(['Protein accession','Protein description','Gene name','Unique peptides', *self.columns])
        for i in range(1,81): sheet.append([f'XP_{i:03d}', '合成验证样本', f'Gene{i:03d}', 2, *[i+n+1 for n in range(6)]])
        other = book.create_sheet('Extra'); other.append(['id','value']); other.append(['A',3])
        book.save(self.input)
        self.config = recipe({'mode':'preprocess', 'dataset':'protein', 'source':str(self.input), 'analysis':self.analysis})

    def test_preview_is_bounded_and_does_not_write_source(self):
        before = self.input.read_bytes()
        result = self.state.input_preview(self.config)
        self.assertEqual(len(result['rows']),50)
        self.assertTrue(result['truncated'])
        self.assertEqual(result['sheets'],['Quantification','Extra'])
        self.assertEqual(len(result['samples']),6)
        self.assertEqual(result['samples'][0]['positive'],50)
        self.assertEqual(self.input.read_bytes(),before)
        self.assertFalse(Path(self.state.settings['results_root']).exists())

    def test_sample_preview_distinguishes_missing_zero_and_invalid(self):
        table={'columns':['LFQ intensity Drug_1'], 'rows':[[None],[0],['NA'],[-1],['Inf'],[4],['bad']]}
        sample=sample_preview(table,'protein',{'case_group':'Drug','control_group':'Vehicle'})[0]
        self.assertEqual((sample['missing'],sample['zeros'],sample['invalid'],sample['positive']),(2,1,3,1))
        self.assertEqual(sample['group'],'Drug')

    def test_design_materialization_preserves_original_and_uses_selected_groups(self):
        before=hashlib.sha256(self.input.read_bytes()).hexdigest()
        rows=[{'column':column,'group':'Con' if i<3 else 'SCRaV'} for i,column in enumerate(self.columns)]
        result=self.state.apply_design({**self.config,'design_rows':rows})
        self.assertTrue(Path(result['source']).is_relative_to(Path(self.state.settings['results_root']) / '.inputs'))
        self.assertEqual(hashlib.sha256(self.input.read_bytes()).hexdigest(),before)
        self.assertEqual(result['quality']['rows'],80)
        with Path(result['design']).open(encoding='utf-8-sig',newline='') as f: design=list(csv.DictReader(f))
        self.assertEqual(design[0],{'column':self.columns[3],'group':'SCRaV'})
        self.assertEqual(design[-1],{'column':self.columns[2],'group':'Con'})

    def test_invalid_group_counts_and_stale_columns_are_rejected(self):
        with self.assertRaisesRegex(PipelineError,'至少两个'):
            self.state.apply_design({**self.config,'design_rows':[{'column':self.columns[0],'group':'SCRaV'}]})
        with self.assertRaisesRegex(ValueError,'过期列'):
            self.state.apply_design({**self.config,'design_rows':[{'column':'not a sample','group':'SCRaV'}]})

    def test_drafts_are_isolated_by_project_and_output_root_and_survive_restart(self):
        old=dict(self.state.settings)
        self.state.save_draft({'workspace':old,'config':self.config})
        reloaded=DesktopState(self.state.settings_path); reloaded.settings=old
        self.assertEqual(reloaded.bootstrap()['draft']['source'],str(self.input))
        self.state.save_settings({'project':'另一个项目','results_root':old['results_root']})
        self.assertIsNone(self.state.bootstrap()['draft'])
        with self.assertRaisesRegex(ValueError,'旧草稿'):
            self.state.save_draft({'workspace':old,'config':self.config})
        self.state.save_settings({'project':old['project'],'results_root':str(self.root/'other-output')})
        self.assertIsNone(self.state.bootstrap()['draft'])
        self.state.save_settings(old)
        self.assertEqual(self.state.bootstrap()['draft']['source'],str(self.input))

    def test_corrupt_draft_is_reported_and_preserved(self):
        self.state.drafts_path.write_text('{broken',encoding='utf-8')
        result=self.state.bootstrap()
        self.assertIsNone(result['draft']); self.assertTrue(result['draft_error'])
        with self.assertRaises(PipelineError): self.state.save_draft({'workspace':self.state.settings,'config':self.config})
        self.assertEqual(self.state.drafts_path.read_text(encoding='utf-8'),'{broken')

    def test_presets_use_existing_schema_and_roundtrip_graph_parameters(self):
        from app import presets
        config={**self.config,'mode':'graph','charts':['pca'],'graph_settings':{'pca':{'dpi':'144','title':'Saved title'}}}
        with patch.object(presets,'PRESETS_DIR',self.root/'presets'):
            save_preset('本轮参数',config)
            loaded=load_preset('本轮参数')
            self.assertEqual(loaded['mode'],'graph')
            self.assertEqual(loaded['graph_settings']['pca']['dpi'],'144')
            old_api=presets.load_presets()[0]
            self.assertEqual(old_api.graph_settings['protein_pca']['title'],'Saved title')
            with self.assertRaisesRegex(PipelineError,'同名'): save_preset('本轮参数',config)

    def test_result_search_numeric_sort_paging_and_whitelist(self):
        output=self.root/'run'; output.mkdir()
        table=output/'data.csv'; table.write_text('Gene name,FC\nA,2\nB,10\nC,3\n',encoding='utf-8')
        result=RunResult(output,{'status':'complete','stage':'preprocess'},{'差异数据':table},'')
        self.state.library.archive_result(result,project='测试项目',dataset='protein',title='测试任务')
        task=self.state.tasks()[0]
        files=self.state.result_tables({'task':task['id']})
        self.assertEqual(len(files),1)
        options={'task':task['id'],'path':files[0]['path'],'sort_column':1,'sort_direction':'desc','limit':2}
        view=self.state.result_table(options)
        self.assertEqual(view['rows'],[['B','10'],['C','3']])
        self.assertEqual(self.state.result_table({**options,'query':'A','search_column':0})['rows'],[['A','2']])
        self.assertEqual(self.state.result_table({**options,'offset':2})['rows'],[['A','2']])
        with self.assertRaises(ValueError): self.state.result_table({**options,'path':str(self.input)})
        self.assertEqual(table.read_text(encoding='utf-8'),'Gene name,FC\nA,2\nB,10\nC,3\n')

    def test_table_cache_invalidates_and_limits_are_explicit(self):
        path=self.root/'table.csv'; path.write_text('id,value\na,2\nb,1\nc,3\n',encoding='utf-8')
        store=TableStore()
        with patch('app.desktop_tables.MAX_ROWS',2): result=store.view(path)
        self.assertTrue(result['truncated']); self.assertEqual(result['read_rows'],2)
        path.write_text('id,value\nx,99\n',encoding='utf-8')
        self.assertEqual(store.view(path)['rows'],[['x','99']])

    def test_unapplied_design_cannot_start_a_job(self):
        with self.assertRaisesRegex(ValueError,'先应用'):
            self.state.start({**self.config,'design_dirty':True})
        self.assertIsNone(self.state.job)

    def test_runtime_probe_checks_versions_without_shell_or_install(self):
        exe=self.root/'Rscript.exe'; exe.write_bytes(b'fixture')
        stdout='VERSION\t4.5.2\n'+''.join(f'PACKAGE\t{p}\t'+('MISSING' if p=='pheatmap' else '1.0')+'\n' for p in R_PACKAGES)
        with patch('app.desktop_runtime.subprocess.run',return_value=subprocess.CompletedProcess([],0,stdout,'')) as run:
            report=probe_runtime(str(exe))
        self.assertTrue(report['available']); self.assertFalse(report['ready'])
        self.assertEqual(report['version'],'4.5.2')
        self.assertEqual(run.call_args.args[0][1],'--vanilla')
        self.assertNotIn('shell',run.call_args.kwargs)
        self.assertEqual(run.call_args.kwargs['timeout'],30)
        self.assertNotIn('install.packages',run.call_args.args[0][3])

    def test_runtime_timeout_and_unexpected_executable_are_reported(self):
        exe=self.root/'Rscript.exe'; exe.write_bytes(b'fixture')
        with patch('app.desktop_runtime.subprocess.run',side_effect=subprocess.TimeoutExpired([],30)):
            self.assertIn('30 秒',probe_runtime(str(exe))['error'])
        other=self.root/'unrelated.exe'; other.write_bytes(b'fixture')
        with patch('app.desktop_runtime.subprocess.run') as run:
            self.assertFalse(probe_runtime(str(other))['available']); run.assert_not_called()

    def test_r_selection_is_persistent_and_candidate_check_does_not_apply(self):
        report={'available':True,'ready':True,'path':'C:/chosen/Rscript.exe','configured_path':'C:/chosen/Rscript.exe'}
        with patch('app.desktop_api.probe_runtime',return_value=dict(report)):
            self.state.check_runtime({'path':'C:/chosen/Rscript.exe'})
        self.assertEqual(self.state.settings['rscript'],'')
        with patch('app.desktop_api.probe_runtime',return_value=dict(report)):
            self.assertTrue(self.state.check_runtime({'path':'C:/chosen/Rscript.exe','save':True})['saved'])
        self.assertEqual(json.loads(self.state.settings_path.read_text(encoding='utf-8'))['rscript'],'C:/chosen/Rscript.exe')
        self.assertEqual(os.environ['PROMS_PASS_RSCRIPT'],'C:/chosen/Rscript.exe')

    def test_explicit_r_path_precedes_bundled_default(self):
        chosen=self.root/'chosen'/'Rscript.exe'; chosen.parent.mkdir(); chosen.touch()
        bundled=self.root/'bundled'; (bundled/'bin'/'x64').mkdir(parents=True); (bundled/'bin'/'x64'/'Rscript.exe').touch()
        with patch.dict(os.environ,{'PROMS_PASS_RSCRIPT':str(chosen)}), patch('app.proteomics.BUNDLED_R_HOME',bundled):
            self.assertEqual(find_rscript(),chosen.resolve())

    def test_studio_r_follows_bundled_r_and_precedes_path(self):
        studio = self.root / 'studio' / 'bin' / 'x64' / 'Rscript.exe'
        studio.parent.mkdir(parents=True)
        studio.touch()
        bundled = self.root / 'bundled'
        local = bundled / 'bin' / 'x64' / 'Rscript.exe'
        with patch('app.proteomics.BUNDLED_R_HOME', bundled), patch.dict(os.environ, {'PROMS_PASS_RSCRIPT': ''}):
            for path in (studio, studio.parents[2]):
                with self.subTest(path=path), patch.dict(os.environ, {'PASS_R_EXE': str(path)}):
                    self.assertEqual(find_rscript(), studio.resolve())
            local.parent.mkdir(parents=True)
            local.touch()
            with patch.dict(os.environ, {'PASS_R_EXE': str(studio)}):
                self.assertEqual(find_rscript(), local.resolve())

    def test_configuration_rejects_unregistered_fields_and_chart_parameters(self):
        with self.assertRaisesRegex(PipelineError,'版本'): recipe({**self.config,'schema_version':2})
        with self.assertRaisesRegex(PipelineError,'未知参数'): recipe({**self.config,'analysis':{'email':'private@example.invalid'}})
        with self.assertRaisesRegex(PipelineError,'未知参数'): recipe({**self.config,'graph_settings':{'pca':{'unknown':'1'}}})

    def test_acetyl_preview_and_design_use_fixed_groups_and_second_header_row(self):
        from app.input_import import ACETYL_META, CANONICAL
        path=self.root/'ace.xlsx'; book=Workbook(write_only=True); sheet=book.create_sheet('Sites')
        sheet.append(['Synthetic acetylation input'])
        columns=['Intensity '+s for s in CANONICAL]
        sheet.append([*ACETYL_META,*columns])
        for n in range(1,4): sheet.append([f'XP_{n}', n, 'K', 'Synthetic', f'Gene{n}', 'AAK', 10,12,14,4,6,8])
        book.save(path); original=path.read_bytes()
        config={**self.config,'source':str(path),'dataset':'acetyl','analysis':{**self.analysis,'case_group':'Other','control_group':'Changed'}}
        preview=self.state.input_preview(config)
        self.assertEqual(preview['header_row'],2)
        self.assertEqual([s['group'] for s in preview['samples']],['SCRaV']*3+['Con']*3)
        config['design_rows']=[{'column':s['column'],'group':s['group']} for s in preview['samples']]
        result=self.state.apply_design(config)
        materialized=self.state.input_preview({**config,'source':result['source'],'design':result['design']})
        self.assertEqual(materialized['read_rows'],3)
        self.assertEqual(materialized['columns'][6:],columns)
        self.assertEqual(path.read_bytes(),original)

    def test_saved_multi_graph_presets_preserve_effective_defaults_for_both_datasets(self):
        from app import presets
        from app.data_workflow import chart_catalog
        with patch.object(presets,'PRESETS_DIR',self.root/'presets'):
            for dataset in ('protein','acetyl'):
                charts=chart_catalog(dataset)
                config={**self.config,'mode':'graph','dataset':dataset,'charts':[c.key for c in charts],'graph_settings':{}}
                save_preset('全部图形 '+dataset,config)
                loaded=load_preset('全部图形 '+dataset)
                expected=next(c for c in charts if c.key=='volcano')
                self.assertEqual(loaded['graph_settings']['volcano']['title'],next(p.default for p in expected.parameters if p.key=='title'))
                self.assertEqual(set(loaded['charts']),set(config['charts']))
                self.assertEqual(loaded['dataset'],dataset)

    def test_incompatible_writexl_is_distinct_from_an_installed_usable_package(self):
        exe=self.root/'Rscript.exe';exe.touch()
        stdout='VERSION\t4.5.2\n'+''.join(f'PACKAGE\t{p}\t'+('INCOMPATIBLE:1.0' if p=='writexl' else '1.0')+'\n' for p in R_PACKAGES)
        with patch('app.desktop_runtime.subprocess.run',return_value=subprocess.CompletedProcess([],0,stdout,'')):
            result=probe_runtime(str(exe))
        item=next(p for p in result['packages'] if p['name']=='writexl')
        self.assertEqual(item['version'],'1.0');self.assertFalse(item['ready']);self.assertFalse(result['ready'])
        self.assertIn('xl_col_spec',item['error'])

    def test_failed_preference_writes_do_not_switch_active_project_or_r(self):
        original=dict(self.state.settings); original_env=os.environ.get('PROMS_PASS_RSCRIPT')
        report={'available':True,'ready':True,'path':'C:/chosen/Rscript.exe','configured_path':'C:/chosen/Rscript.exe'}
        with patch('app.desktop_api.write_json',side_effect=OSError('unwritable')):
            with self.assertRaises(OSError): self.state.save_settings({'project':'new','results_root':str(self.root/'new')})
            self.assertEqual(self.state.settings,original)
            with patch('app.desktop_api.probe_runtime',return_value=report):
                with self.assertRaises(OSError): self.state.check_runtime({'path':'C:/chosen/Rscript.exe','save':True})
            self.assertEqual(self.state.settings,original)
            self.assertEqual(os.environ.get('PROMS_PASS_RSCRIPT'),original_env)

    def test_python_job_ignores_stale_r_path_but_preprocess_requires_r(self):
        self.state.settings['rscript']='C:/removed/Rscript.exe'
        with patch('app.desktop_api.rscript_path',side_effect=PipelineError('R missing')) as lookup:
            with self.assertRaisesRegex(PipelineError,'R missing'): self.state.start(self.config)
            self.assertIsNone(self.state.job)
            lookup.reset_mock()
            with patch.object(self.state,'check',return_value={'errors':[]}), patch.object(self.state,'_execute',side_effect=RuntimeError('fixture worker')):
                source=self.root/'graph-result';source.mkdir()
                self.state.start({**self.config,'source':str(source),'mode':'graph','charts':['pca']})
                deadline=time.monotonic()+5
                while self.state.job.get('task_id') is None and time.monotonic()<deadline: time.sleep(.02)
            lookup.assert_not_called()
            self.assertIsNotNone(self.state.job['task_id'])

    def test_result_tables_disambiguate_same_filenames_using_declared_modules(self):
        records=[]
        for module in ('protein_pca','protein_rsd'):
            folder=self.root/module;folder.mkdir();table=folder/'plot_data.csv';table.write_text('sample,value\nA,1\n',encoding='utf-8')
            image=folder/'plot.png';image.touch()
            records.append({'source_dir':str(folder),'metrics':{'module':module},'files':[{'path':str(table),'label':'plot_data.csv'},{'path':str(image),'label':'PNG'}]})
        with patch.object(self.state,'_task',return_value={'id':'task','title':'绘图','records':records,'images':[]}):
            result=self.state.result_tables({'task':'task'})
        self.assertEqual(len({item['label'] for item in result}),2)
        self.assertEqual({item['source_dir'] for item in result},{str(self.root/'protein_pca'),str(self.root/'protein_rsd')})
        self.assertTrue(any('PCA' in item['label'] for item in result))
        self.assertEqual({path for item in result for path in item['figure_files']},{str(self.root/module/'plot.png') for module in ('protein_pca','protein_rsd')})

    def test_overview_first_workbooks_open_primary_data_sheet_and_allow_switching_to_overview(self):
        pro_de = self.root / 'pro_DE.xlsx'
        book = Workbook()
        overview = book.active
        overview.title = '蛋白组统计总览'
        overview['B2'] = '蛋白组统计总览'
        overview['B6'], overview['C6'], overview['D6'], overview['E6'], overview['F6'], overview['G6'] = (
            '比较口径', '条目数', '上调', '下调', '未达阈值', '无法计算'
        )
        overview['B7'], overview['C7'], overview['D7'], overview['E7'], overview['F7'], overview['G7'] = (
            '常规差异比较', 10, 2, 3, 5, 0
        )
        overview['B9'], overview['D9'], overview['E9'] = '最终合计（含组特异）', 4, 6
        data_sheet = book.create_sheet('All')
        data_sheet.append(['Protein accession', 'Gene name', *self.columns, 'FC (SCRaV/Con)', 'P-value'])
        data_sheet.append(['XP_001', 'Gene1', 10, 12, 14, 4, 5, 6, 2.4, 0.01])
        book.create_sheet('Up').append(['Protein accession', 'Gene name'])
        book.create_sheet('实验组特异检出').append(['Protein accession', 'Gene name'])
        book.save(pro_de)

        ace_merged = self.root / 'ace_pro_merged.xlsx'
        ace_book = Workbook()
        ace_overview = ace_book.active
        ace_overview.title = '乙酰化统计总览'
        ace_overview['B2'] = '乙酰化统计总览'
        ace_overview['B7'], ace_overview['C7'], ace_overview['D7'], ace_overview['E7'] = (
            '比较口径', '基因数', '上调', '下调'
        )
        ace_overview['B11'], ace_overview['D11'], ace_overview['E11'] = '最终合计（三项来源）', 9, 15
        ace_book.create_sheet('Merged_Data').append(['ACE protein accession', 'Gene name', 'FC (Corrected)', 'P-value (Corrected)'])
        ace_filtered = ace_book.create_sheet('All_Filtered')
        ace_filtered.append(['ACE protein accession', 'Gene name', 'FC (Corrected)', 'P-value (Corrected)'])
        ace_filtered.append(['XP_101', 'AceGene1', 2.0, 0.02])
        ace_book.save(ace_merged)

        blank_other = self.root / 'blank_header.xlsx'
        blank_book = Workbook()
        blank_book.active.title = 'CustomSheet'
        blank_book.active['B2'] = 'not row 1'
        blank_book.save(blank_other)

        store = TableStore()
        pro_default = store.view(pro_de)
        self.assertEqual(pro_default['sheet'], 'All')
        self.assertEqual(pro_default['sheets'][0], '蛋白组统计总览')
        self.assertEqual(pro_default['rows'][0][:2], ['XP_001', 'Gene1'])

        pro_summary = store.view(pro_de, {'sheet': '蛋白组统计总览'})
        self.assertEqual(pro_summary['sheet'], '蛋白组统计总览')
        self.assertEqual(pro_summary['columns'], ['B 列', 'C 列', 'D 列', 'E 列', 'F 列', 'G 列'])
        self.assertIn(['最终合计（含组特异）', None, 4, 6, None, None], pro_summary['rows'])
        pro_search = store.view(pro_de, {'sheet': '蛋白组统计总览', 'query': '最终合计'})
        self.assertEqual(pro_search['total'], 1)

        pro_explicit_header = store.view(pro_de, {'sheet': '蛋白组统计总览', 'header_row': 6})
        self.assertEqual(pro_explicit_header['columns'][1:], ['比较口径', '条目数', '上调', '下调', '未达阈值', '无法计算'])

        ace_default = store.view(ace_merged)
        self.assertEqual(ace_default['sheet'], 'All_Filtered')
        self.assertEqual(ace_default['sheets'][0], '乙酰化统计总览')
        self.assertEqual(ace_default['rows'], [['XP_101', 'AceGene1', 2.0, 0.02]])

        ace_summary = store.view(ace_merged, {'sheet': '乙酰化统计总览'})
        self.assertEqual(ace_summary['sheet'], '乙酰化统计总览')
        self.assertEqual(ace_summary['columns'], ['B 列', 'C 列', 'D 列', 'E 列'])
        self.assertIn(['最终合计（三项来源）', None, 9, 15], ace_summary['rows'])

        with self.assertRaisesRegex(PipelineError, '所选表头为空'):
            store.view(blank_other)


if __name__ == '__main__': unittest.main()
