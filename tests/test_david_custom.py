"""Independent lists: original rows, deliberate selection and shared SOAP pipeline."""
import csv,hashlib,json,tempfile,unittest,xml.etree.ElementTree as ET
from pathlib import Path
from dataclasses import replace,asdict
from unittest.mock import patch
from openpyxl import Workbook,load_workbook
from app import david_analysis as d,presets
from app.david_custom import inspect_source,preview_list,preview_inputs,require_valid,_mapping,batch_inputs,reusable_rules
from app.output_paths import scoped_run_root
from app.proteomics import PipelineError,RunResult
from app.workflow_config import compile_workflow

def reply(method,value):
    raw=f'<Envelope><{method}Response><return>{value}</return></{method}Response></Envelope>'.encode()
    return ET.fromstring(raw),raw

class Service:
    """Offline only; tests never authenticate or submit to the public service."""
    def __init__(self,*args,**kwargs):self.calls=[];self.population='0'
    def call(self,method,*args):
        self.calls.append((method,args))
        if method=="getListReport":raise AssertionError("逐条映射报告不应下载")
        values={'authenticate':'true','getConversionTypes':'ENTREZ_GENE_ID,REFSEQ_PROTEIN',
                'addList':'1.0','getSpecies':'Homo sapiens(3)','setCurrentSpecies':'0','getCurrentSpecies':'0',
                'getAllPopulationNames':'Homo sapiens(100),ProMS_PASS_background(20)','getCurrentPopulation':self.population,
                'getCurrentList':'0','setCurrentList':'0','setCurrentPopulation':'1','setCategories':','.join(d.CATEGORIES),
                'getChartReport':'<categoryName>GOTERM_BP_DIRECT</categoryName><termName>GO:000001:test pathway</termName><listHits>3</listHits><listTotals>3</listTotals><popHits>10</popHits><popTotals>100</popTotals><ease>0.02</ease><benjamini>0.8</benjamini><foldEnrichment>10</foldEnrichment><bonferroni>0.3</bonferroni><afdr>0.4</afdr><fisher>0.01</fisher><geneIds>7157,1956,5290</geneIds>'}
        if method=='setCurrentPopulation':self.population=str(args[0])
        return reply(method,values[method])

class IndependentListsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.config=dict(set_name='Mid_Down',foreground={'text':'7157 1956 5290'},background_mode='david')
    def table(self):
        path=self.root/'九象限基因列表.xlsx';b=Workbook();b.active.title='说明';b.active.append(['不是数据'])
        s=b.create_sheet('实际数据');s.append(['所属象限','任意蛋白编号甲','任意蛋白编号乙','数值'])
        s.append(['Mid_Down','XP_001.1','XP_011.2',1]);s.append(['Up_Up','XP_002.1','XP_012.2',4]);s.append(['Mid_Down','XP_003.1','XP_013.2',3]);b.save(path)
        return path
    def test_no_preprocessed_result_direct_geneid_prepares_without_network(self):
        with scoped_run_root(self.root/'output'),patch.object(d,'_source',side_effect=AssertionError('no history')),patch.object(d,'DavidSOAPClient',side_effect=AssertionError('no network')):
            r=d.run_david_analysis('','custom','custom','Homo sapiens','',id_type='ENTREZ_GENE_ID',analysis_mode='custom',custom_inputs=self.config,prepare_only=True)
        self.assertEqual(r.metrics['submitted_id_count'],'3');self.assertEqual(r.metrics['direction'],'custom')
        self.assertEqual(r.run_dir.name,'01_自定义基因集GO和KEGG富集')
    def test_sheet_and_arbitrary_column_are_explicit_including_multiple_candidates(self):
        path=self.table();spec={'path':str(path),'column':2}
        self.assertTrue(inspect_source(spec)['needs_sheet'])
        with self.assertRaisesRegex(PipelineError,'请选择工作表'):preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')
        spec['sheet']='实际数据'
        with self.assertRaisesRegex(PipelineError,'选择提交编号列'):preview_list({'path':str(path),'sheet':'实际数据'},'REFSEQ_PROTEIN','Homo sapiens')
        p=preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')
        self.assertEqual(p['identifiers'],['XP_011','XP_012','XP_013']);self.assertEqual(p['audit'][0]['source_row'],'2')
        self.assertEqual(p['audit'][0]['raw_id'],'XP_011.2')
    def test_nine_quadrant_filter_uses_only_chosen_rules(self):
        path=self.table();before=path.read_bytes()
        spec={'path':str(path),'sheet':'实际数据','column':1,'conditions':[{'column':0,'op':'eq','value':'Mid_Down'}]}
        p=preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')
        self.assertEqual((p['raw_count'],p['selected_count'],p['unique_count']),(3,2,2));self.assertEqual(p['identifiers'],['XP_001','XP_003'])
        self.assertEqual(before,path.read_bytes());self.assertEqual(p['condition_labels'][0]['column'],'1: 所属象限')
    def test_numeric_and_text_rules_and_or_do_not_evaluate_code(self):
        spec={'path':str(self.table()),'sheet':'实际数据','column':1,'conditions':[{'column':0,'op':'eq','value':'Mid_Down'},{'column':3,'op':'gt','value':'2'}]}
        self.assertEqual(preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')['identifiers'],['XP_003'])
        spec['logic']='OR';self.assertEqual(preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')['unique_count'],3)
        spec['conditions'][0]['op']='__import__'
        with self.assertRaisesRegex(PipelineError,'运算符'):preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')
    def test_csv_tsv_txt_and_no_header_preserve_original_line_numbers(self):
        for suffix,delimiter in (('.csv',','),('.tsv','\t'),('.txt','\t')):
            with self.subTest(suffix=suffix):
                p=self.root/('list'+suffix);p.write_text('7157'+delimiter+'甲\n1956'+delimiter+'乙\n',encoding='utf-8')
                r=preview_list({'path':str(p),'has_header':False,'column':0},'ENTREZ_GENE_ID','Homo sapiens')
                self.assertEqual(r['identifiers'],['7157','1956']);self.assertEqual(r['audit'][0]['source_row'],'1')
        p=self.root/'one.txt';p.write_text('7157\n1956',encoding='utf-8')
        self.assertEqual(preview_list({'path':str(p),'has_header':False,'column':0},'ENTREZ_GENE_ID','Homo sapiens')['unique_count'],2)
    def test_issues_and_duplicates_are_visible_and_need_deliberate_valid_only(self):
        p=self.root/'issues.csv';p.write_text('IDs\n7157\n7157\n\nnot-an-id\n',encoding='utf-8')
        config={**self.config,'foreground':{'path':str(p),'column':0}}
        preview=preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens');self.assertFalse(preview['valid'])
        self.assertEqual(preview['foreground']['counts']['duplicate'],1);self.assertEqual(preview['foreground']['counts']['empty'],1)
        with self.assertRaisesRegex(PipelineError,'issues.csv.*行5'):require_valid(preview)
        config['allow_valid_only']=True;require_valid(preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens'))
        with scoped_run_root(self.root/'explicit-valid-subset'):
            result=d.run_david_analysis('','custom','custom','Homo sapiens','',analysis_mode='custom',custom_inputs=config,id_type='ENTREZ_GENE_ID',prepare_only=True)
        self.assertEqual(result.metrics['missing_rows'],'1');self.assertEqual(result.metrics['invalid_id_rows'],'1')
    def test_background_is_independent_and_missing_ids_are_never_intersected(self):
        config={**self.config,'background_mode':'file','background':{'text':'7157 1956'}}
        p=preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens');self.assertEqual(p['background_missing'],['5290'])
        with self.assertRaisesRegex(PipelineError,'5290'):require_valid(p)
        self.assertEqual(p['foreground']['identifiers'],['7157','1956','5290'])
        self.assertIsNone(preview_inputs(self.config,'ENTREZ_GENE_ID','Homo sapiens')['background'])
    def test_result_conversion_distinguishes_unmatched_conflict_one_to_many(self):
        file=self.root/'mapping.xlsx';b=Workbook();s=b.active;s.title='All'
        s.append(['Gene name','Protein accession','NCBI GeneID','Annotation status']);s.append(['A','XP_001.1','1','confirmed']);s.append(['A','XP_002.1','2','confirmed']);s.append(['B','XP_003.1','3','ambiguous']);b.save(file)
        run=RunResult(self.root,{'stage':'preprocess','species':'Homo sapiens'},{},'')
        spec={'text':'A B C','conversion':'result','input_id_type':'OFFICIAL_GENE_SYMBOL','mapping_source':str(self.root)}
        with patch.object(d,'_source',return_value=(run,file,'All')),patch('app.analysis_data.table_for',return_value=(file,'All')):
            p=preview_list(spec,'REFSEQ_PROTEIN','Homo sapiens')
        self.assertEqual([r['decision'] for r in p['audit']],['one_to_many','conflict','unmatched'])
    def test_no_cross_species_reference_mapping(self):
        with self.assertRaisesRegex(PipelineError,'未跨物种'):
            _mapping({'conversion':'reference','input_id_type':'REFSEQ_PROTEIN'},'OFFICIAL_GENE_SYMBOL','Homo sapiens')
    def test_actual_shared_soap_pipeline_exports_named_workbook_and_local_audit(self):
        service=Service()
        with scoped_run_root(self.root/'online-simulated'),patch.object(d,'_source',side_effect=AssertionError('independent direct IDs must not read history')),patch.object(d,'DavidSOAPClient',return_value=service):
            r=d.run_david_analysis('','custom','custom','Homo sapiens','fixture@example.invalid',id_type='ENTREZ_GENE_ID',analysis_mode='custom',custom_inputs=self.config)
        self.assertEqual(r.metrics['status'],'complete')
        self.assertNotIn('getListReport',[m for m,a in service.calls])
        self.assertNotIn('service_report_records',r.metrics)
        self.assertFalse((r.run_dir/'service_mapping.json').exists())
        self.assertFalse((r.run_dir/'david_mapping_response.xml').exists())
        self.assertNotIn('映射报告',r.log)
        self.assertTrue((r.run_dir/'foreground_import_audit.csv').is_file())
        self.assertIn(('addList',('7157,1956,5290','ENTREZ_GENE_ID','Mid_Down',0)),service.calls)
        b=load_workbook(r.files['富集结果 Excel'],read_only=True);self.addCleanup(b.close)
        self.assertEqual(b.sheetnames,['Mid_Down']);rows=list(b.active.values);self.assertIn('成员基因名',rows[0]);self.assertIn('[未匹配:7157]',rows[1][-1])
        self.assertEqual(r.metrics['david_mapping_fraction'],'1.0')
        for file in r.run_dir.glob('*'):
            if file.suffix in {'.json','.csv','.tsv','.log','.txt'}:self.assertNotIn('fixture@example.invalid',file.read_text(encoding='utf-8-sig'))
    def test_david_type_rejection_and_zero_mapping_are_separate(self):
        for types,ratio,error in [('REFSEQ_PROTEIN','1','当前接口'),('ENTREZ_GENE_ID','0','未识别任何')]:
            service=Service();call=service.call
            def fake(method,*args):return reply(method,types if method=='getConversionTypes' else ratio) if method in {'getConversionTypes','addList'} else call(method,*args)
            with scoped_run_root(self.root/error),patch.object(d,'DavidSOAPClient',return_value=service),patch.object(service,'call',side_effect=fake):
                with self.assertRaisesRegex(PipelineError,error):d.run_david_analysis('','custom','custom','Homo sapiens','fixture@example.invalid',analysis_mode='custom',custom_inputs=self.config,id_type='ENTREZ_GENE_ID')
    def test_normal_empty_enrichment_completes_with_named_sheet(self):
        service=Service();call=service.call
        with scoped_run_root(self.root/'empty'),patch.object(d,'DavidSOAPClient',return_value=service),patch.object(service,'call',side_effect=lambda m,*a:reply(m,'') if m=='getChartReport' else call(m,*a)):
            r=d.run_david_analysis('','custom','custom','Homo sapiens','fixture@example.invalid',analysis_mode='custom',custom_inputs=self.config,id_type='ENTREZ_GENE_ID')
        self.assertEqual(r.metrics['status'],'complete');self.assertIn('无富集',r.metrics['result_note'])
    def test_batch_rules_do_not_store_data_and_custom_flow_needs_no_preprocess(self):
        rule={**self.config,'foreground':{'path':'private.xlsx','text':'7157','column':2,'sheet':'第二张'}}
        recipe=presets.WorkflowPreset('自定义集合',('david_enrichment',),presets.DEFAULT_DESIGN,{}, {},david_settings={'analysis_mode':'custom','species':'Homo sapiens','id_type':'ENTREZ_GENE_ID','custom_rules':json.dumps(rule)})
        recipe=presets._validate_preset(recipe)
        self.assertNotIn('private.xlsx',recipe.david_settings['custom_rules']);self.assertNotIn('7157',recipe.david_settings['custom_rules'])
        row=presets.BatchItem(label='两组交集',gene_set_inputs=json.dumps(self.config))
        self.assertEqual(compile_workflow(recipe).missing(asdict(row)),())
        self.assertNotIn('preprocess_dir',compile_workflow(recipe).required)
    def test_batch_preset_resume_reuses_success_and_preserves_old_files(self):
        recipe=presets.WorkflowPreset('独立批次',('david_enrichment','go_bubble'),presets.DEFAULT_DESIGN,{}, {},david_settings={'analysis_mode':'custom','species':'Homo sapiens','id_type':'ENTREZ_GENE_ID'})
        rows=[presets.BatchItem(label='两组交集',gene_set_inputs=json.dumps(self.config))]
        with scoped_run_root(self.root/'first'),patch.object(d,'DavidSOAPClient',return_value=Service()),patch.object(presets,'run_graph',side_effect=RuntimeError('simulate failed graph')):
            first=presets.run_batch(recipe,rows,david_email='fixture@example.invalid')
        self.assertEqual(first.items[0].failed_stage,'go_bubble');self.assertIn('david_enrichment',first.items[0].stage_results)
        old=first.items[0].stage_results['david_enrichment'].run_dir
        snapshot={str(p):p.read_bytes() for p in old.rglob('*') if p.is_file()}
        def graph(*args,**kw):
            from app.output_paths import new_run_dir
            folder=new_run_dir('go',dataset='custom');file=folder/'plot.csv';file.write_text('kept');return RunResult(folder,{'status':'complete','kind':'go'},{'绘图数据':file},'')
        with scoped_run_root(self.root/'resumed'),patch.object(presets,'run_david_analysis',side_effect=AssertionError('successful service must not rerun')),patch.object(presets,'run_graph',side_effect=graph):
            resumed=presets.run_batch(recipe,rows,resume_from=first.run_dir)
        self.assertEqual(resumed.status,'complete');self.assertEqual(resumed.items[0].stage_results['david_enrichment'].run_dir,old)
        self.assertEqual(snapshot,{str(p):p.read_bytes() for p in old.rglob('*') if p.is_file()})

    def test_changed_source_invalidates_confirmed_preview_even_with_valid_only(self):
        file=self.root/'confirmed.txt';file.write_text('7157\n1956',encoding='utf-8')
        config={**self.config,'foreground':{'path':str(file),'has_header':False,'column':0}}
        preview=preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens')
        config['expected_selection_signature']=preview['selection_signature']
        file.write_text('7157\n5290',encoding='utf-8');config['allow_valid_only']=True
        with self.assertRaisesRegex(PipelineError,'重新预览'):require_valid(preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens'))

    def test_shared_graph_contract_accepts_custom_collection_metadata(self):
        from app.module_contracts import get_module
        for key in ('go_bubble','kegg_bubble'):
            values=get_module(key).validate_settings({'dataset':'自定义基因集','direction':'Mid_Down'})
            self.assertEqual(values['direction'],'Mid_Down');self.assertEqual(values['benjamini_threshold'],'1')

    def test_no_report_download_preserves_species_and_custom_background_checks(self):
        config={**self.config,'background_mode':'file','background':{'text':'7157 1956 5290 100'}}
        service=Service()
        with scoped_run_root(self.root/'custom-background'),patch.object(d,'DavidSOAPClient',return_value=service):
            result=d.run_david_analysis('','custom','custom','Homo sapiens','fixture@example.invalid',id_type='ENTREZ_GENE_ID',analysis_mode='custom',custom_inputs=config)
        methods=[m for m,a in service.calls]
        self.assertNotIn('getListReport',methods)
        self.assertLess(methods.index('getCurrentPopulation'),methods.index('getChartReport'))
        self.assertEqual(result.metrics['david_current_species'],'0')
        self.assertEqual(result.metrics['david_population_name'],'ProMS_PASS_background')
        self.assertEqual(result.metrics['background_mapping_fraction'],'1.0')
        self.assertTrue(result.files['富集结果 Excel'].is_file())
        bad=Service();call=bad.call
        def wrong_background(method,*args):return reply(method,'0') if method=='getCurrentPopulation' else call(method,*args)
        with scoped_run_root(self.root/'rejected-background'),patch.object(d,'DavidSOAPClient',return_value=bad),patch.object(bad,'call',side_effect=wrong_background):
            with self.assertRaisesRegex(PipelineError,'未启用所选自定义背景'):
                d.run_david_analysis('','custom','custom','Homo sapiens','fixture@example.invalid',id_type='ENTREZ_GENE_ID',analysis_mode='custom',custom_inputs=config)
        self.assertNotIn('getChartReport',[m for m,a in bad.calls])
