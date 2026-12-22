"""Regression coverage for identifier normalization and background population state."""
import csv
import hashlib
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from app import david_analysis as d
from app import david_inputs as inputs
from app.proteomics import PipelineError


def reply(method,value):
    raw=f'<Envelope><Body><{method}Response><return>{value}</return></{method}Response></Body></Envelope>'.encode()
    return ET.fromstring(raw),raw


class PopulationClient:
    def __init__(self, reject=False, wrong_population=False):
        self.calls=[];self.population='0';self.active_list='0';self.species='0'
        self.reject=reject;self.wrong_population=wrong_population
    def call(self,method,*args):
        self.calls.append((method,args))
        if method=='authenticate': value='true'
        elif method=='getConversionTypes': value='REFSEQ_PROTEIN,ENTREZ_GENE_ID'
        elif method=='addList':
            if args[-1]==1:
                self.population='1';self.species='0';value='0' if self.reject else '1'
            else:value='1'
        elif method=='getSpecies': value='Siniperca chuatsi(2)'
        elif method=='getCurrentSpecies': value=self.species
        elif method=='setCurrentSpecies': self.species=str(args[0]);self.population='0';value='0'
        elif method=='getCurrentList': value=self.active_list
        elif method=='setCurrentList': self.active_list=str(args[0]);self.population='0';value='0'
        elif method=='getAllPopulationNames': value='Siniperca chuatsi(100),ProMS_PASS_background(3)'
        elif method=='getCurrentPopulation': value='0' if self.wrong_population else self.population
        elif method=='setCurrentPopulation':self.population=str(args[0]);value=self.population
        elif method=='setCategories': value=','.join(d.CATEGORIES)
        elif method=='getChartReport':
            assert self.active_list=='0'
            if any(m=='addList' and a[-1]==1 for m,a in self.calls): assert self.population=='1'
            value='<categoryName>GOTERM_BP_DIRECT</categoryName><termName>GO:0000001~test process</termName><listHits>2</listHits><listTotals>2</listTotals><popHits>2</popHits><popTotals>3</popTotals><ease>0.1</ease><benjamini>0.2</benjamini><foldEnrichment>1</foldEnrichment>'
        else:raise AssertionError(method)
        return reply(method,value)


class DavidBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'source';self.source.mkdir()
        self.book=self.source/'pro_DE.xlsx'
        book=Workbook();book.remove(book.active)
        header=['Protein accession','Protein description','Gene name']
        rows=[('XP_1.1','a [Siniperca chuatsi]','geneA'),('XP_2.3','b [Siniperca chuatsi]','LOC3'),('XP_3.1','c [Siniperca chuatsi]','geneA'),('XP_1.2','a [Siniperca chuatsi]','geneA')]
        for name,values in (('All',rows),('Up',[rows[1]]),('Down',[rows[0],rows[2],rows[3]])):
            sheet=book.create_sheet(name);sheet.append(header)
            for row in values:sheet.append(row)
        book.save(self.book)
        for name in ('pro_centered.xlsx','volcano_input.csv'):(self.source/name).write_bytes(b'fixture')
        self.manifest(self.source/'run_info.tsv',{'status':'complete','stage':'preprocess','pro_DE_md5':hashlib.md5(self.book.read_bytes()).hexdigest()})
        patcher=patch.object(d,'RUNS_DIR',self.root/'runs');patcher.start();self.addCleanup(patcher.stop)
    def manifest(self,path,values):
        with path.open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f,delimiter='\t');writer.writerow(('key','value'));writer.writerows(values.items())
    def run_analysis(self,**kwargs):
        return d.run_david_analysis(self.source,'protein','down','Siniperca chuatsi','private@example.org',id_type='REFSEQ_PROTEIN',**kwargs)
    def test_refseq_versions_and_isoforms_audited_with_source_background(self):
        before=self.book.read_bytes()
        result=self.run_analysis(prepare_only=True,background_mode='source')
        self.assertEqual(result.metrics['submitted_genes'],'2')
        self.assertEqual(result.metrics['duplicate_rows'],'1')
        self.assertEqual(result.metrics['background_ids'],'3')
        self.assertEqual(result.metrics['background_unique_source_genes'],'2')
        self.assertEqual(result.metrics['background_sheet'],'All')
        self.assertEqual(self.book.read_bytes(),before)
        with result.files['基因列表 CSV'].open(encoding='utf-8-sig') as f:
            self.assertEqual([r['refseq_protein'] for r in csv.DictReader(f)],['XP_1','XP_3'])
    def test_loc_policy_applies_to_both_sets(self):
        r=self.run_analysis(prepare_only=True,background_mode='source',loc_policy='exclude')
        self.assertEqual(r.metrics['background_ids'],'2')
        self.assertIn('excluded_LOC',r.files['背景检查 CSV'].read_text(encoding='utf-8-sig'))
    def test_custom_symbol_files_map_to_source_ids_and_keep_snapshots(self):
        fg=self.root/'PNAD.txt';fg.write_text('geneA\n',encoding='utf-8')
        bg=self.root/'background.csv';bg.write_text('gene_symbol\ngeneA\nLOC3\n',encoding='utf-8')
        r=self.run_analysis(prepare_only=True,background_mode='file',background_file=str(bg),foreground_file=str(fg))
        self.assertEqual(r.metrics['submitted_genes'],'2');self.assertEqual(r.metrics['background_ids'],'3')
        self.assertEqual(r.metrics['foreground_unique_source_genes'],'1')
        self.assertEqual((r.run_dir/'foreground_input.txt').read_bytes(),fg.read_bytes())
        self.assertEqual((r.run_dir/'background_input.csv').read_bytes(),bg.read_bytes())
    def test_background_missing_foreground_stops_before_network(self):
        bg=self.root/'background.txt';bg.write_text('LOC3\n',encoding='utf-8')
        with patch.object(d,'DavidSOAPClient') as client:
            with self.assertRaisesRegex(PipelineError,'不在背景内'):
                self.run_analysis(background_mode='file',background_file=str(bg))
            client.assert_not_called()
    def test_unmapped_external_symbol_stops_before_network(self):
        fg=self.root/'PNAD.txt';fg.write_text('other_species_gene\n',encoding='utf-8')
        with patch.object(d,'DavidSOAPClient') as client:
            with self.assertRaisesRegex(PipelineError,'不能对应'):
                self.run_analysis(foreground_file=str(fg))
            client.assert_not_called()
    def test_wrong_species_stops_before_network(self):
        with patch.object(d,'DavidSOAPClient') as client:
            with self.assertRaisesRegex(PipelineError,'物种'):
                d.run_david_analysis(self.source,'protein','down','Danio rerio','private@example.org',id_type='REFSEQ_PROTEIN')
            client.assert_not_called()
    def test_custom_population_is_selected_after_restoring_list_and_species(self):
        client=PopulationClient()
        with patch.object(d,'DavidSOAPClient',return_value=client):r=self.run_analysis(background_mode='source')
        self.assertEqual(r.metrics['david_population_name'],'ProMS_PASS_background')
        self.assertEqual(r.metrics['background_mapping_fraction'],'1.0')
        self.assertEqual(r.metrics['status'],'complete')
        self.assertEqual([a for m,a in client.calls if m=='addList'],[('XP_1,XP_3','REFSEQ_PROTEIN','ProMS_PASS_protein_down',0),('XP_1,XP_2,XP_3','REFSEQ_PROTEIN','ProMS_PASS_background',1)])
        for p in r.run_dir.iterdir():self.assertNotIn(b'private@example.org',p.read_bytes())
    def test_zero_background_mapping_stops_without_chart_or_fallback(self):
        client=PopulationClient(reject=True)
        with patch.object(d,'DavidSOAPClient',return_value=client):
            with self.assertRaisesRegex(PipelineError,'未回退'):self.run_analysis(background_mode='source')
        self.assertNotIn('getChartReport',[m for m,a in client.calls])
    def test_wrong_active_population_stops_without_chart(self):
        client=PopulationClient(wrong_population=True)
        with patch.object(d,'DavidSOAPClient',return_value=client):
            with self.assertRaisesRegex(PipelineError,'未启用'):self.run_analysis(background_mode='source')
        self.assertNotIn('getChartReport',[m for m,a in client.calls])
    def test_default_population_recorded_and_no_background_uploaded(self):
        client=PopulationClient()
        with patch.object(d,'DavidSOAPClient',return_value=client):r=self.run_analysis()
        self.assertEqual(r.metrics['david_population_name'],'Siniperca chuatsi')
        self.assertEqual(len([m for m,a in client.calls if m=='addList']),1)
    def test_unused_background_path_is_not_read(self):
        r=self.run_analysis(prepare_only=True,background_mode='david',background_file='missing.txt')
        self.assertEqual(r.metrics['background'],'DAVID default')
    def test_ambiguous_file_columns_fail(self):
        p=self.root/'bad.csv';p.write_text('gene_symbol,refseq_protein\ngeneA,XP_1\n',encoding='utf-8')
        with self.assertRaisesRegex(PipelineError,'多个编号列'):inputs.file_values(p)
    def test_acetyl_background_uses_all_filtered_and_original_ace_accession(self):
        folder=self.root/'acetyl';folder.mkdir();file=folder/'ace_pro_merged.xlsx'
        b=Workbook();b.remove(b.active)
        for name in ('All_Filtered','Down (FC<=0.667 & P<0.05)'):
            s=b.create_sheet(name);s.append(('Gene name','ACE protein accession','Correction protein accession','Protein description'));s.append(('geneA','XP_9.2','XP_999.1','a [Siniperca chuatsi]'))
        b.save(file);data=folder/'acetyl_results.csv';data.write_text('fixture',encoding='utf-8')
        self.manifest(folder/'run_info.tsv',{'status':'complete','stage':'acetyl','module':'acetylation','workbook_md5':hashlib.md5(file.read_bytes()).hexdigest(),'csv_md5':hashlib.md5(data.read_bytes()).hexdigest()})
        r=d.run_david_analysis(folder,'acetyl','down','Siniperca chuatsi','',id_type='REFSEQ_PROTEIN',background_mode='source',prepare_only=True)
        self.assertEqual(r.metrics['background_sheet'],'All_Filtered')
        with r.files['背景列表 CSV'].open(encoding='utf-8-sig') as f:self.assertEqual(list(csv.DictReader(f)),[{'refseq_protein':'XP_9'}])

if __name__=='__main__':unittest.main()
