"""Input/UI contracts for the custom workspace; no public network requests."""
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openpyxl import Workbook
from app.desktop_api import DesktopState
from app.desktop_custom import check_module, module_catalog, shape, table
from app.custom_inputs import bindings, effective, row_missing, row_calculation
from app import presets
from app.proteomics import PipelineError


def matrix_fixture(folder):
    path=folder/'矩阵 中文.xlsx'
    book=Workbook();book.active.title='说明';book.active.append(['SYNTHETIC ONLY'])
    sheet=book.create_sheet('定量数据');sheet.append(['说明行'])
    sheet.append(['ID','Label',*[f'S{i}' for i in range(1,7)],'Ratio','P'])
    for i in range(1,31):
        sheet.append([f'ID{i}',f'G{i}',*[100+i*(j+1)+(i%4)*j for j in range(6)],2 if i%2 else .4,.01])
    book.save(path)
    rules={'sheet':'定量数据','header_row':2,'id_column':'ID','label_column':'Label','scale':'原始强度','case_group':'处理','control_group':'对照','samples':[{'column':f'S{i}','sample':f'样本{i}','group':'处理' if i<=3 else '对照','order':i} for i in range(1,7)],'fc_column':'Ratio','p_column':'P','fc_scale':'FC','comparison':'处理/对照'}
    return path,rules


class CustomDesktopTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.state=DesktopState(self.root/'settings.json')
        self.state.settings={'project':'Synthetic','results_root':str(self.root/'results'),'rscript':''}
        self.path,self.rules=matrix_fixture(self.root)

    def test_catalog_covers_every_old_registered_graph_and_real_runner(self):
        from app.graphs import catalog
        self.assertEqual({m['key'] for m in module_catalog()},{g.key for g in catalog()}|{'david_enrichment'})
        self.assertTrue(all(m['runner'].startswith('app.') for m in module_catalog()))

    def test_sheet_header_columns_grouping_preview_and_hash(self):
        before=hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.assertTrue(table({'path':str(self.path)})['needs_sheet'])
        missing=table({'path':str(self.path),'sheet':'nonexistent old sheet'})
        self.assertTrue(missing['needs_sheet']);self.assertIn('定量数据',missing['sheets'])
        value={'inputs':{'protein_matrix_file':str(self.path)},'settings':{'matrix_source':'自定义文件','matrix_import':json.dumps(self.rules)}}
        result=check_module('protein_pca',value)
        self.assertTrue(result['valid']);self.assertEqual(result['details']['source_rows'],'30')
        self.assertEqual(result['details']['samples'],[f'样本{i}' for i in range(1,7)])
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(),before)
        broken={**self.rules,'scale':'log2值'}
        with self.assertRaisesRegex(PipelineError,'不接受log2'):
            check_module('protein_pca',{**value,'settings':{**value['settings'],'matrix_import':json.dumps(broken)}})

    def test_omics_custom_drafts_and_projects_are_independent(self):
        self.state.save_draft({'workspace':self.state.settings,'config':{'mode':'graph','dataset':'protein','source':'result-dir','editing_chart':'rsd'}})
        value={'schema_version':1,'module':'protein_pca','modules':{'protein_pca':{'inputs':{'protein_matrix_file':str(self.path)},'settings':{'matrix_source':'自定义文件','matrix_import':json.dumps(self.rules)}}}}
        self.state.custom.save({'workspace':self.state.settings,'config':value})
        restored=DesktopState(self.state.settings_path);restored.settings=dict(self.state.settings)
        self.assertEqual(restored.custom.catalog()['draft'],value)
        self.assertEqual(restored.bootstrap()['draft']['source'],'result-dir')
        self.assertEqual(restored.bootstrap()['draft']['editing_chart'],'rsd')
        restored.settings['project']='another'
        self.assertEqual(restored.custom.catalog()['draft']['modules'],{})

    def test_only_selected_custom_charts_require_the_custom_entry(self):
        import time
        source=self.root/'result-directory';source.mkdir()
        payload={'mode':'graph','dataset':'protein','source':str(source),'charts':['rsd'],'graph_settings':{'pca':{'matrix_source':'自定义文件'}}}
        with patch.object(self.state,'check',return_value={'errors':[]}),patch.object(self.state,'_execute',side_effect=PipelineError('Synthetic worker stop')):
            self.state.start(payload)
            until=time.monotonic()+5
            while self.state.job['status']=='running' and time.monotonic()<until: time.sleep(.01)
        self.assertEqual(self.state.job['error'],'Synthetic worker stop')
        with self.assertRaisesRegex(ValueError,'独立文件配置已保留'):
            self.state.start({**payload,'charts':['pca']})

    def test_invalid_old_mapping_is_preserved_and_never_executed(self):
        value={'schema_version':1,'module':'protein_pca','modules':{'protein_pca':{'inputs':{},'settings':{'matrix_import':'{invalid legacy'}}}}
        self.assertEqual(shape(value),value)
        with self.assertRaises(PipelineError):check_module('protein_pca',value['modules']['protein_pca'])
        with self.assertRaisesRegex(PipelineError,'无法转换'):bindings({'graph_inputs':{'protein_pca':{'settings':{'unknown':'1'}}}})

    def test_unreadable_draft_requires_explicit_reset_and_byte_identical_backup(self):
        original=b'{unreadable legacy draft'
        self.state.custom.draft_path.write_bytes(original)
        self.assertTrue(self.state.custom.catalog()['draft_error'])
        value={'module':'protein_pca','modules':{}}
        with self.assertRaisesRegex(PipelineError,'旧草稿未能转换'):
            self.state.custom.save({'workspace':self.state.settings,'config':value})
        self.assertEqual(self.state.custom.draft_path.read_bytes(),original)
        self.state.custom.save({'workspace':self.state.settings,'config':value,'reset':True})
        self.assertEqual(next((self.root/'draft-backups').iterdir()).read_bytes(),original)

    def test_copy_task_restores_only_its_active_graph_without_rewriting_history(self):
        folder=self.root/'historical-task';folder.mkdir()
        saved={'schema_version':1,'module':'protein_pca','modules':{'protein_pca':{'inputs':{},'settings':{}},'protein_rsd':{'inputs':{},'settings':{'title':'unrelated old draft'}}}}
        path=folder/'custom-config.json';path.write_text(json.dumps(saved),encoding='utf-8');before=path.read_bytes()
        with patch.object(self.state,'_task',return_value={'folder':str(folder)}):
            restored=self.state.custom.dispatch('task-config',{'task':'historical'})
        self.assertEqual(set(restored['modules']),{'protein_pca'})
        self.assertEqual(path.read_bytes(),before)

    def test_per_graph_bindings_plan_isolation_and_input_snapshots(self):
        from app.resume_store import input_snapshot
        raw={'protein_pca':{'inputs':{'protein_matrix_file':str(self.path)},'settings':{'matrix_source':'自定义文件','matrix_import':json.dumps(self.rules)}}}
        row={'label':'合成','graph_inputs':json.dumps(raw)}
        preset=presets.WorkflowPreset('binding',('protein_pca',),presets.DEFAULT_DESIGN,{}, {})
        self.assertEqual(row_missing(preset,row),[])
        from app.workflow_config import compile_workflow,active_row
        self.assertEqual(compile_workflow(preset).missing(row),())
        normalized_row=active_row(preset,row)
        self.assertEqual(json.loads(normalized_row['graph_inputs'])['protein_pca']['inputs']['protein_matrix_file'],str(self.path.resolve()))
        own,inputs=effective(preset,row,'protein_pca')
        self.assertEqual(inputs['protein_matrix_file'],str(self.path))
        self.assertEqual(preset.graph_settings,{})
        self.assertEqual(effective(preset,row,'protein_rsd')[0].graph_settings,{})
        self.assertIn(str(self.path.resolve()),input_snapshot(row))
        changed=json.loads(row['graph_inputs']);changed['protein_pca']['settings']['font_size']='12'
        self.assertEqual(row_calculation(row),row_calculation({**row,'graph_inputs':json.dumps(changed)}))
        changed['protein_pca']['inputs']['protein_matrix_file']='different.xlsx'
        self.assertNotEqual(row_calculation(row),row_calculation({**row,'graph_inputs':json.dumps(changed)}))

    def test_david_lists_preview_never_connects_and_requires_current_confirmation(self):
        value={'inputs':{'gene_set_name':'合成集','gene_set_inputs':json.dumps({'foreground':{'text':'7157 1956'},'background_mode':'file','background':{'text':'7157 1956 5290'}})},'settings':{'analysis_mode':'custom','id_type':'ENTREZ_GENE_ID','species':'Homo sapiens'}}
        with patch('app.david_analysis.DavidSOAPClient',side_effect=AssertionError('network forbidden')):
            result=check_module('david_enrichment',value)
            self.assertTrue(result['valid']);self.assertEqual(result['david']['foreground']['identifiers'],['7157','1956'])
            config={'module':'david_enrichment','modules':{'david_enrichment':value}}
            with self.assertRaisesRegex(PipelineError,'确认'):
                self.state.custom.run({'config':config,'workspace':self.state.settings})
            with self.assertRaisesRegex(PipelineError,'已变化'):
                self.state.custom.run({'config':config,'workspace':self.state.settings,'confirm_online':True,'selection_signature':'stale'})

    def test_explicit_volcano_orientation_reuses_fc_adapter_without_changing_p(self):
        from app.graph_custom_volcano import read_custom_volcano
        settings={'input_sheet':'定量数据','header_row':'2','fc_column':'Ratio','p_column':'P','id_column':'ID','gene_column':'Label','fc_scale':'FC'}
        forward=read_custom_volcano(self.path,'protein',settings)
        reverse=read_custom_volcano(self.path,'protein',{**settings,'fc_comparison':'对照组/实验组'})
        for left,right in zip(forward['data'],reverse['data']):
            self.assertAlmostEqual(left['fc']*right['fc'],1)
            self.assertEqual(left['p_value'],right['p_value'])

    def test_enrichment_sheet_selection_does_not_merge_independent_directions(self):
        path=self.root/'chart.xlsx';book=Workbook();book.remove(book.active)
        for name,identifier in [('Up','GO:0000001'),('Down','GO:0000002')]:
            sheet=book.create_sheet(name);sheet.append(['Category','Term','Count','P-Value','Benjamini','Fold Enrichment']);sheet.append(['GOTERM_BP_DIRECT',identifier+'~Synthetic',3,.01,.02,2])
        book.save(path)
        result=check_module('go_bubble',{'inputs':{'enrichment_path':str(path)},'settings':{'input_sheet':'Down','direction':'Down'}})
        self.assertEqual([r['term_id'] for r in result['terms']],['GO:0000002'])
        pending=check_module('go_bubble',{'inputs':{'enrichment_path':str(path)},'settings':{'input_sheet':'Down','direction':'Down','selection_mode':'指定通路 ID'}})
        self.assertFalse(pending['valid']);self.assertTrue(pending['terms'])
        with self.assertRaisesRegex(PipelineError,'不一致'):
            check_module('go_bubble',{'inputs':{'enrichment_path':str(path)},'settings':{'input_sheet':'Down','direction':'Up'}})

    def test_joint_graph_preview_uses_actual_data_sheets_not_overview(self):
        pro_dir = self.root / 'pro_run'
        ace_dir = self.root / 'ace_run'
        pro_dir.mkdir()
        ace_dir.mkdir()

        centered = Workbook()
        centered.active.title = 'Summary'
        centered.active.append(['metric', 'value'])
        centered.active.append(['input_rows', 1])
        norm = centered.create_sheet('Normalized_FC_Pval')
        norm.append(['Protein accession', 'Gene name', 'LFQ intensity SCRaV_1'])
        norm.append(['XP_001', 'GeneA', 100])
        centered.save(pro_dir / 'pro_centered.xlsx')

        pro_de = Workbook()
        pro_de.active.title = '蛋白组统计总览'
        pro_de.active['B2'] = '蛋白组统计总览'
        all_sheet = pro_de.create_sheet('All')
        all_sheet.append(['Protein accession', 'Gene name', 'FC (SCRaV/Con)', 'P-value'])
        all_sheet.append(['XP_001', 'GeneA', 2.0, 0.01])
        pro_de.save(pro_dir / 'pro_DE.xlsx')

        ace_merged = Workbook()
        ace_merged.active.title = '乙酰化统计总览'
        ace_merged.active['B2'] = '乙酰化统计总览'
        merged = ace_merged.create_sheet('Merged_Data')
        merged.append(['ACE protein accession', 'Gene name', 'FC (Corrected)', 'P-value (Corrected)'])
        merged.append(['XP_001', 'GeneA', 1.8, 0.02])
        filtered = ace_merged.create_sheet('All_Filtered')
        filtered.append(['ACE protein accession', 'Gene name', 'FC (Corrected)', 'P-value (Corrected)'])
        ace_merged.save(ace_dir / 'ace_pro_merged.xlsx')

        ace_raw = Workbook()
        ace_raw.active.title = 'Sites'
        ace_raw.active.append(['Synthetic note'])
        ace_raw.active.append(['Protein accession', 'Position', 'Gene name'])
        ace_raw.active.append(['XP_001', 12, 'GeneA'])
        ace_raw.save(ace_dir / 'ace.xlsx')

        joint_inputs = {'preprocess_dir': str(pro_dir), 'acetyl_dir': str(ace_dir)}
        nine = check_module('nine_quadrant', {'inputs': joint_inputs, 'settings': {}})
        self.assertTrue(nine['valid'])
        self.assertEqual([t['sheet'] for t in nine['tables']], ['All', 'Merged_Data'])
        self.assertEqual(nine['tables'][0]['headers'], ['Protein accession', 'Gene name', 'FC (SCRaV/Con)', 'P-value'])
        self.assertEqual(nine['tables'][1]['headers'], ['ACE protein accession', 'Gene name', 'FC (Corrected)', 'P-value (Corrected)'])

        venn = check_module('gene_venn', {'inputs': joint_inputs, 'settings': {}})
        self.assertEqual([t['sheet'] for t in venn['tables']], ['Normalized_FC_Pval', 'Merged_Data'])

        comp = check_module('composition', {'inputs': joint_inputs, 'settings': {}})
        self.assertEqual([t['sheet'] for t in comp['tables']], ['Normalized_FC_Pval', 'Merged_Data', 'Sites'])
        self.assertEqual(comp['tables'][2]['headers'], ['Protein accession', 'Position', 'Gene name'])


if __name__=='__main__':unittest.main()
