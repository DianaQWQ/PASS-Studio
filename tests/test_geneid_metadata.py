import csv,json,tempfile,unittest,gzip
from pathlib import Path
from unittest.mock import patch
from app.maxquant_import import read_annotations
from app.maxquant_reference import ncbi_annotations
from app.david_custom import preview_inputs,require_valid
from app.proteomics import PipelineError
from app import presets
import test_maxquant_import as fixtures
from test_maxquant_import import write_tsv

class GeneIDTests(unittest.TestCase):
 def setUp(self):
  self.fx=fixtures.MaxQuantTests('test_exact_output_schemas_numeric_raw_order_and_site_position');self.fx.setUp();self.addCleanup(self.fx.doCleanups)
 def reference(self, rows, with_id=True):
  head=['# feature','product_accession','symbol','GeneID'] if with_id else ['# feature','product_accession','symbol']
  write_tsv(self.fx.reference,head,[{'# feature':'CDS','product_accession':a,'symbol':g,'GeneID':i} for a,g,i in rows]);return read_annotations(self.fx.reference)
 def test_exact_same_record_and_many_proteins_one_geneid(self):
  a=self.reference([('P2','gene2','123'),('P1','gene1','123')]);self.assertEqual(a.lookup('P2')[0],'gene2')
  self.assertEqual(a.lookup_geneid('P2'),('123','ncbi_reference_exact','123'));self.assertEqual(a.lookup_geneid('P1')[0],'123')
 def test_missing_conflict_invalid_version_and_LOC_not_guessed(self):
  a=self.reference([('P2.1','LOC12345',''),('P1','g','234'),('P1','g','235'),('bad','g','123.0')])
  self.assertEqual(a.lookup_geneid('P2.2'),('','unmapped',''));self.assertEqual(a.lookup_geneid('P2.1')[0],'')
  self.assertEqual(a.lookup_geneid('P1'),('','reference_conflict','234;235'));self.assertEqual(a.lookup_geneid('bad')[1],'reference_invalid_geneid')
 def test_partial_reference_does_not_fill_unknown_record(self):
  a=self.reference([('P2','gene2','123'),('P2','gene2','')]);self.assertEqual(a.lookup_geneid('P2'),('','reference_incomplete','123'))
 def test_missing_GeneID_column_preserves_name(self):
  a=self.reference([('P2','gene2','')],False);self.assertEqual(a.lookup('P2')[0],'gene2');self.assertEqual(a.lookup_geneid('P2')[0],'')
 def test_import_retains_rows_and_string_type_in_both_omics(self):
  self.reference([('P2','gene2','123'),('P1','gene1','123')])
  self.fx.write(pro=[self.fx.pro,{**self.fx.pro,'Protein IDs':'P1','Majority protein IDs':'P1','id':'11'}])
  r=self.fx.run_import()
  from app.xlsx_reader import load_workbook
  for name,skip in [('pro.xlsx',0),('ace.xlsx',1)]:
   b=load_workbook(r.run_dir/name,read_only=True,data_only=True)
   try:
    rows=list(b.worksheets[0].iter_rows(min_row=skip+1));h=[c.value for c in rows[0]];index=h.index('NCBI GeneID')
    self.assertEqual(index,len(h)-1);self.assertTrue(all(row[index].value=='123' and row[index].data_type=='s' for row in rows[1:]))
   finally:b.close()
  self.assertEqual(r.metrics['protein_output'],'2')
  c=dict(set_name='ID列',foreground={'path':str(r.run_dir/'pro.xlsx'),'sheet':'Sheet1','column':10},background_mode='david')
  p=preview_inputs(c,'ENTREZ_GENE_ID','Siniperca chuatsi');require_valid(p);self.assertEqual(p['foreground']['identifiers'],['123']);self.assertEqual(p['foreground']['counts']['duplicate'],1)
 def test_conflict_is_blank_with_original_name_and_audit_candidates(self):
  self.reference([('P2','gene2','123'),('P2','gene2','124')]);r=self.fx.run_import();row=self.fx.rows(r.run_dir/'pro.xlsx')[1]
  self.assertEqual(row[2],'gene2');self.assertIn(row[-1],(None,''))
  with (r.run_dir/'整理明细.csv').open(encoding='utf-8-sig') as f: audit=list(csv.DictReader(f))
  self.assertEqual(audit[0]['gene_id_candidates'],'123;124');self.assertEqual(audit[0]['gene_id_status'],'reference_conflict')
 def test_reference_triple_API_unchanged_and_GFF_explicit_GeneID(self):
  self.reference([('P2','gene2','123')]);self.assertEqual(list(ncbi_annotations(self.fx.reference)),[('P2','gene2','')])
  p=self.fx.root/'x.gff';p.write_text('##gff-version 3\nchr\tN\tgene\t1\t8\t.\t+\t.\tID=g;Name=LOC999;Dbxref=GeneID:234\nchr\tN\tCDS\t1\t8\t.\t+\t0\tParent=g;protein_id=P2\n',encoding='utf-8')
  self.assertEqual(list(ncbi_annotations(p,include_geneid=True)),[('P2','LOC999','','234')])
 def test_removed_symbol_selectors_and_old_recipe_require_choice(self):
  from app.david_ui import ID_CHOICES
  from app.preset_ui import DAVID_IDS
  self.assertEqual(set(ID_CHOICES.values()),{'REFSEQ_PROTEIN','ENTREZ_GENE_ID'});self.assertEqual(ID_CHOICES,DAVID_IDS)
  raw=dict(schema_version=presets.PRESET_SCHEMA_VERSION,name='旧编号',stages=['david_enrichment'],design_file='',analysis={},plot={},david_settings={'species':'Siniperca chuatsi','id_type':'OFFICIAL_GENE_SYMBOL'})
  original=json.dumps(raw,sort_keys=True);p=presets.decode_preset(raw)
  self.assertIn('重新选择',p.migration_note);self.assertEqual(p.david_settings['id_type'],'OFFICIAL_GENE_SYMBOL');self.assertEqual(original,json.dumps(raw,sort_keys=True))
  with self.assertRaisesRegex(PipelineError,'提交类型已移除'):presets._validate_preset(p)
 def test_preprocessed_GeneID_uses_explicit_column(self):
  from app.david_inputs import select_table
  from app.proteomics import RunResult
  from openpyxl import Workbook
  path=self.fx.root/'native.xlsx';book=Workbook();book.active.title='Up'
  book.active.append(['Gene name','NCBI GeneID']);book.active.append(['LOC999','123']);book.save(path)
  with patch('app.david_analysis._source',return_value=(RunResult(self.fx.root,{'stage':'preprocess'},{},''),path,'Up')):
   self.assertEqual(select_table(self.fx.root,'protein','up','ENTREZ_GENE_ID').genes,('123',))
 def test_old_symbol_GUI_actions_stop_with_clear_reselection_notice(self):
  from app.david_ui import DavidPanel
  from types import SimpleNamespace
  fake=SimpleNamespace(app=SimpleNamespace(running=False),id_type_var=SimpleNamespace(get=lambda:'Official Gene Symbol'))
  for method,args in ((DavidPanel._edit_custom,()),(DavidPanel._start,(True,))):
   with patch('app.david_ui.messagebox.showerror') as show:
    method(fake,*args);self.assertIn('重新选择',show.call_args.args[1])
