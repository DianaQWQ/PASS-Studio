import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.desktop_api import DesktopState
from app.desktop_resources import ResourceSampler
from app.desktop_separated import families, validate,dispatch
from app.desktop_custom import _read_preview, module_catalog, table
from app.column_bindings import resolve_column
from app.proteomics import PipelineError
from app.desktop_workspace import recipe,workspace_key,write_json


class WorkspaceTests(unittest.TestCase):
    def test_preview_cache_paginates_and_detects_same_size_same_timestamp_edit(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'preview.csv'
            path.write_text('ID,Value\n' + ''.join(f'row{i:03d},{i:03d}\n' for i in range(100)), encoding='utf-8')
            spec = {'path': str(path)}
            with patch('app.desktop_custom._read_preview', wraps=_read_preview) as reader:
                first = table(spec)
                second = table({**spec, 'offset': 50})
                self.assertEqual(first['rows'][0], [2, ['row000', '000']])
                self.assertEqual(second['rows'][0], [52, ['row050', '050']])
                self.assertEqual(second['original_rows'][0][0], 51)
                self.assertEqual(reader.call_count, 1)
                snapshot = path.stat()
                path.write_bytes(path.read_bytes().replace(b'row000', b'new000', 1))
                os.utime(path, ns=(snapshot.st_atime_ns, snapshot.st_mtime_ns))
                self.assertEqual(table(spec)['rows'][0][1][0], 'new000')
                self.assertEqual(reader.call_count, 2)
                self.assertEqual(table({**spec, 'header_row': 2})['rows'][0][0], 3)
                self.assertEqual(reader.call_count, 3)

    def test_unconvertible_task_identity_is_rejected_instead_of_matching_another_task(self):
        value={'schema_version':1,'module':'pca','sources':{},'values':{},'results':{'generic_pca':{'status':'complete'}}}
        original=json.dumps(value)
        with self.assertRaisesRegex(PipelineError,'身份字段无法转换'):validate(value)
        self.assertEqual(json.dumps(value),original)
    def test_historical_graph_restore_keeps_other_modules_and_original_config(self):
        with tempfile.TemporaryDirectory() as temp:
            state=DesktopState(Path(temp)/'settings.json')
            old=recipe({'mode':'graph','dataset':'acetyl','source':'original.xlsx','charts':['pca'],'graph_settings':{'pca':{'matrix_source':'自定义文件','matrix_import':'{"sheet":"Selected"}'}}})
            before=json.dumps(old)
            with patch('app.david_email_settings.load_email',return_value=''):
                catalog=dispatch(state,'catalog',{'page':'plot'})
                catalog['draft']['values']['generic_bar']={'module':'generic_bar','value':{'inputs':{},'settings':{'title':'retained'}}}
                dispatch(state,'draft',{'page':'plot','workspace':state.settings,'config':catalog['draft']})
                dispatch(state,'restore-workflow',{'page':'plot','workspace':state.settings,'config':old})
                result=dispatch(state,'catalog',{'page':'plot'})['draft']
            self.assertEqual(result['values']['generic_bar']['value']['settings']['title'],'retained')
            self.assertEqual(result['values']['acetyl_pca:file']['value']['inputs']['acetyl_matrix_file'],'original.xlsx')
            self.assertEqual(result['sources']['pca'],'acetyl_pca:file')
            self.assertEqual(json.dumps(old),before)
    def test_misplaced_candidate_module_is_rekeyed_without_changing_runner(self):
        original=recipe({'mode':'preprocess','dataset':'protein','source':'original.xlsx'})
        result=DesktopState.validate_workflows({'selected':'maxquant','modules':{'maxquant':original}})
        self.assertEqual(result,{'selected':'protein','modules':{'protein':original}})
        other=recipe({**original,'source':'other.xlsx'})
        with self.assertRaisesRegex(PipelineError,'不能自动合并'):DesktopState.validate_workflows({'selected':'maxquant','modules':{'maxquant':original,'protein':other}})
    def test_maxquant_inspection_metadata_is_not_an_executable_option(self):
        with tempfile.TemporaryDirectory() as temp:
            state=DesktopState(Path(temp)/'settings.json')
            with patch('app.preparation.inspect_preparation',return_value={'suggested_options':{'reference_file':'ref.txt','assembly':'GCF_SYNTH','fasta_sha256':'audit-hash'}}):
                result=state.inspect({'source':'synthetic'})
            self.assertEqual(result['suggested_options'],{'reference_file':'ref.txt'})
            self.assertEqual(result['source_metadata'],{'assembly':'GCF_SYNTH','fasta_sha256':'audit-hash'})
    def test_old_graph_draft_migrates_for_a_new_project_without_rewriting_old_file(self):
        with tempfile.TemporaryDirectory() as temp:
            state=DesktopState(Path(temp)/'settings.json');key=workspace_key(state.settings)
            old=recipe({'mode':'graph','dataset':'protein','source':'original.xlsx','charts':['pca'],'graph_settings':{'pca':{'matrix_source':'自定义文件','matrix_import':'{"sheet":"Data"}'}}})
            write_json(state.drafts_path,{'schema_version':1,'projects':{key:old}});before=state.drafts_path.read_bytes()
            path=state.settings_path.with_name(state.settings_path.stem+'-separated-plot.json')
            write_json(path,{'schema_version':1,'projects':{'other-project':{'schema_version':1,'module':'pca','sources':{},'values':{}}}})
            result=dispatch(state,'catalog',{'page':'plot'})
            self.assertEqual(result['draft_error'],'')
            self.assertEqual(result['draft']['sources']['pca'],'protein_pca:file')
            self.assertEqual(result['draft']['values']['protein_pca:file']['value']['inputs']['protein_matrix_file'],'original.xlsx')
            self.assertEqual(state.drafts_path.read_bytes(),before)

    def test_david_header_guard_preserves_old_position_and_blocks_changed_header(self):
        from app.david_custom import preview_list
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'ids.csv';path.write_text('NCBI GeneID,Gene name\n7157,TP53\n',encoding='utf-8')
            spec={'path':str(path),'column':0,'column_header':'1: NCBI GeneID'}
            self.assertEqual(preview_list(spec,'ENTREZ_GENE_ID','Homo sapiens')['identifiers'],['7157'])
            path.write_text('Changed,Gene name\n7157,TP53\n',encoding='utf-8')
            with self.assertRaisesRegex(PipelineError,'表头已失效'):preview_list(spec,'ENTREZ_GENE_ID','Homo sapiens')
            self.assertEqual(spec['column'],0)
            self.assertEqual(preview_list({'text':'7157 1956','column':5,'column_header':'old'},'ENTREZ_GENE_ID','Homo sapiens')['identifiers'],['7157','1956'])

    def test_every_registered_module_has_one_navigation_family(self):
        catalog={m['key'] for m in module_catalog('all')}
        actual=[v.split(':')[0] for f in families() for v in f['variants']]
        self.assertEqual(set(actual)|{'david_enrichment','site_count'},catalog)
        for key in catalog-{'david_enrichment','site_count'}:
            self.assertEqual(sum(any(v.split(':')[0]==key for v in f['variants']) for f in families()),1)
        self.assertTrue(all(not f['key'].startswith(('protein_','acetyl_')) for f in families()[:9]))

    def test_position_and_header_both_required_for_duplicate_names(self):
        headers=['ID','Value','Value']
        self.assertEqual(resolve_column(headers,'@col:3:Value'),2)
        with self.assertRaisesRegex(PipelineError,'重复'):resolve_column(headers,'Value')
        with self.assertRaisesRegex(PipelineError,'失效'):resolve_column(['ID','Changed','Value'],'@col:2:Value')
        self.assertEqual(resolve_column(headers,'ID'),0)

    def test_preview_pages_original_rows_without_modifying_the_file(self):
        with tempfile.TemporaryDirectory() as temp:
            source=Path(temp)/'large.csv';raw='ID,Value,Value\n'+''.join(f'{i},{i*2},{i*3}\n' for i in range(120))
            source.write_text(raw,encoding='utf-8')
            result=table({'path':str(source),'offset':50})
            self.assertEqual(result['original_rows'][0],[51,['49','98','147']])
            self.assertEqual(result['row_count'],120)
            self.assertEqual(len(result['original_rows']),50)
            self.assertEqual(source.read_text(encoding='utf-8'),raw)

    def test_draft_results_added_without_losing_original_values(self):
        value={'schema_version':1,'module':'pca','sources':{},'values':{'generic_pca':{'module':'generic_pca','value':{'inputs':{},'settings':{'title':'retained'}}}}}
        result=validate(value)
        self.assertEqual(result['values'],value['values']);self.assertEqual(result['results'],{})
        self.assertNotIn('results',value)

    def test_process_groups_do_not_double_count_and_pid_reuse_is_not_cpu(self):
        samples=iter([
            [dict(pid=1,created=1,group='python',cpu=2,rss=100),dict(pid=2,created=2,group='r',cpu=3,rss=200)],
            [dict(pid=1,created=1,group='python',cpu=2.2,rss=150),dict(pid=2,created=2,group='r',cpu=3.5,rss=180)],
            [dict(pid=1,created=1,group='python',cpu=2.3,rss=120),dict(pid=2,created=5,group='r',cpu=20,rss=50)],
            [dict(pid=1,created=1,group='python',cpu=2.4,rss=110)],
        ])
        clock=iter([0.,1.,2.,3.]);sampler=ResourceSampler(lambda:next(samples),lambda:next(clock))
        self.assertIsNone(sampler.sample('job',True)['python']['cpu_percent'])
        result=sampler.sample('job',True)
        self.assertAlmostEqual(result['python']['cpu_percent'],20)
        self.assertEqual(result['r']['cpu_percent'],50)
        self.assertEqual(result['r']['peak_rss_bytes'],200)
        result=sampler.sample('job',True)
        self.assertIsNone(result['r']['cpu_percent'])
        final=sampler.sample('job',False)
        self.assertEqual(final['r']['processes'],0);self.assertIsNone(final['r']['rss_bytes'])
        self.assertEqual(final['r']['peak_rss_bytes'],200)
        self.assertEqual(sampler.sample('job',False),final)


if __name__=='__main__':unittest.main()
