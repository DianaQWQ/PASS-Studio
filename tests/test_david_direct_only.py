"""Direct-only import behavior, legacy rejection and background scope regressions."""
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from dataclasses import asdict,replace
from openpyxl import Workbook
from app.david_custom import preview_list,preview_inputs,require_valid,batch_inputs,reusable_rules
from app.proteomics import PipelineError
from app import presets
from app.workflow_config import compile_workflow

class DirectOnlyTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.folder=Path(self.temp.name)
  self.config=dict(set_name='独立集合',foreground={'text':'7157 1956','column':None},background_mode='david')
 def test_paste_automatically_uses_single_column_and_all_tokens(self):
  p=preview_list({'text':'7157,1956;5290','column':None,'header_row':8,'has_header':True},'ENTREZ_GENE_ID','Homo sapiens')
  self.assertEqual(p['identifiers'],['7157','1956','5290']);self.assertEqual(p['audit'][0]['source_row'],'1')
 def test_nonfirst_sheet_imports_every_row_of_explicit_column_without_filters(self):
  path=self.folder/'list.xlsx';b=Workbook();b.active.title='说明';s=b.create_sheet('数据')
  s.append(['类别','甲','乙']);s.append(['Mid_Down',7157,5290]);s.append(['Up_Up',1956,100]);b.save(path)
  with self.assertRaisesRegex(PipelineError,'提交编号列'):preview_list({'path':str(path),'sheet':'数据','column':None},'ENTREZ_GENE_ID','Homo sapiens')
  p=preview_list({'path':str(path),'sheet':'数据','column':1},'ENTREZ_GENE_ID','Homo sapiens')
  self.assertEqual(p['identifiers'],['7157','1956']);self.assertNotIn('conditions',p)
 def test_legacy_conversion_and_conditions_stop_before_history_or_network(self):
  for legacy in ({'conversion':'result'},{'conversion':'reference'},{'conditions':[{'column':0,'op':'eq','value':'7157'}]}):
   with self.subTest(legacy=legacy),patch('app.david_analysis._source',side_effect=AssertionError('no legacy execution')):
    with self.assertRaisesRegex(PipelineError,'已移除.*重新提供.*重新预览'):
     preview_inputs({**self.config,'foreground':{'text':'7157',**legacy}},'ENTREZ_GENE_ID','Homo sapiens')
 def test_harmless_old_direct_options_removed_from_reusable_rules(self):
  value=reusable_rules({'foreground':{'column':0,'conversion':'direct','input_id_type':'REFSEQ_PROTEIN','conditions':[],'logic':'OR','mapping_source':'unused','mapping_dataset':'acetyl'}})
  self.assertEqual(value['foreground'],{'column':0})
 def test_explicit_row_background_wins_over_all_preset_defaults(self):
  for mode in ('david','file','source'):
   own={**self.config,'background_mode':mode,'background':{'text':'7157 1956 5290','source_dir':'chosen','source_dataset':'acetyl'}}
   for default in ('david','file','source'):
    self.assertEqual(batch_inputs({'background_mode':default},{'label':'row','gene_set_inputs':json.dumps(own)})['background_mode'],mode)
 def test_new_independent_config_defaults_to_david(self):
  self.assertEqual(batch_inputs({}, {'label':'new'})['background_mode'],'david')
 def test_direct_foreground_and_background_never_load_preprocessing(self):
  config={**self.config,'background_mode':'file','background':{'text':'7157 1956 5290','column':None}}
  with patch('app.david_analysis._source',side_effect=AssertionError('not a source background')):
   p=preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens');require_valid(p)
  self.assertEqual(p['foreground']['identifiers'],['7157','1956'])
 def test_source_background_has_dedicated_source_and_keeps_validation(self):
  from app.david_analysis import GeneSelection
  selection=GeneSelection(self.folder,self.folder/'all.xlsx','hash','protein','up','All',('7157','1956'),(), 'ENTREZ_GENE_ID','NCBI GeneID','Homo sapiens')
  config={**self.config,'background_mode':'source','background':{'source_dir':'dedicated','source_dataset':'acetyl'}}
  with patch('app.david_inputs.select_table',return_value=selection) as choose:
   p=preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens');require_valid(p)
  self.assertEqual(choose.call_args.args[:2],('dedicated','acetyl'));self.assertTrue(choose.call_args.kwargs['background'])
  with patch('app.david_inputs.select_table',side_effect=PipelineError('run_info.tsv missing')):
   with self.assertRaisesRegex(PipelineError,'背景.*run_info.tsv'):preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens')
 def test_row_background_does_not_create_preset_missing_file_requirement(self):
  recipe=presets.WorkflowPreset('scope',('david_enrichment',),presets.DEFAULT_DESIGN,{}, {},david_settings={'analysis_mode':'custom','species':'Homo sapiens','id_type':'ENTREZ_GENE_ID','background_mode':'file'})
  row=presets.BatchItem(label='row',gene_set_inputs=json.dumps(self.config))
  self.assertEqual(compile_workflow(recipe).missing(asdict(row)),())
  row=replace(row,gene_set_inputs=json.dumps({**self.config,'background_mode':'file','background':{}}))
  self.assertIn('background_file',compile_workflow(recipe).missing(asdict(row)))
 def test_unchanged_legacy_direct_preview_fingerprint_remains_usable(self):
  import hashlib
  config={**self.config,'foreground':{'text':'7157 1956','column':0,'conversion':'direct','conditions':[],'logic':'OR'}}
  p=preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens');fg=p['foreground']
  counts=dict.fromkeys(('conflict','empty','filter_invalid','invalid','one_to_many','unmatched','duplicate','included','filtered_out'),0);counts['included']=2
  expected=hashlib.sha256(json.dumps([[fg['identifiers'],fg['source_sha256'],2,counts]],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
  config['expected_selection_signature']=expected;require_valid(preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens'))
 def test_old_preset_retains_blocked_notice_instead_of_discarding_rule(self):
  rules={'foreground':{'column':0,'conditions':[{'column':0,'op':'eq','value':'7157'}]}}
  recipe=presets.WorkflowPreset('legacy',('david_enrichment',),presets.DEFAULT_DESIGN,{}, {},david_settings={'analysis_mode':'custom','species':'Homo sapiens','id_type':'ENTREZ_GENE_ID','custom_rules':json.dumps(rules)})
  raw={'schema_version':presets.PRESET_SCHEMA_VERSION,**asdict(recipe)};before=json.dumps(raw,sort_keys=True);loaded=presets.decode_preset(raw);self.assertEqual(before,json.dumps(raw,sort_keys=True))
  config=batch_inputs(loaded.david_settings,{'label':'legacy','foreground_file':'processed.txt'})
  with self.assertRaisesRegex(PipelineError,'已移除'):preview_inputs(config,'ENTREZ_GENE_ID','Homo sapiens')
 def test_project_roundtrip_preserves_row_background_and_dedicated_source(self):
  from app.project_files import save_session,load_session
  config={**self.config,'background_mode':'source','background':{'source_dir':str(self.folder),'source_dataset':'acetyl'}}
  state={'project_name':'test','david':{'analysis_mode':'自定义基因集分析','custom_inputs':config},'presets':{'rows':[{'label':'own','gene_set_inputs':json.dumps(config)}]}}
  path=self.folder/'state.proms.json';save_session(path,state);restored=load_session(path)
  self.assertEqual(restored['state']['david']['custom_inputs'],config)
  self.assertEqual(batch_inputs({'background_mode':'david'},restored['state']['presets']['rows'][0])['background_mode'],'source')
