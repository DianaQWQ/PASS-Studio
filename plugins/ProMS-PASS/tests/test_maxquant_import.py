"""Meaningful conversion checks: schemas, raw values, annotations and handoff."""
import csv,json,hashlib,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import load_workbook
from app.maxquant_import import (run_maxquant_import,inspect_maxquant,SampleMap,selected_samples,read_annotations)
from app.maxquant_reference import fasta_annotations,ncbi_annotations
from app.results_library import ResultsLibrary
from app.proteomics import PipelineError,RunResult
from app import presets

SAMPLES=['Con_1','Con_2','Con_3','SCRaV_1','SCRaV_2','SCRaV_3']
PH=['Protein IDs','Majority protein IDs','Unique peptides','Fasta headers','Reverse','Potential contaminant','Only identified by site','id']+['LFQ intensity '+s for s in SAMPLES]+['Intensity '+s for s in SAMPLES]
AH=['Proteins','Leading proteins','Protein','Position','Positions within proteins','Amino acid','Fasta headers','Localization prob','Reverse','Potential contaminant','id','Acetyl (K) Probabilities']+['Intensity '+s for s in SAMPLES]+['Intensity '+s+'___1' for s in SAMPLES]

def write_tsv(path,header,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=header,delimiter='\t');w.writeheader();w.writerows({k:row.get(k,'') for k in header} for row in rows)

class MaxQuantTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.txt=self.root/'source/results/combined/txt';self.txt.mkdir(parents=True)
        self.pro={'Protein IDs':'P1;P2','Majority protein IDs':'P2;P1','Unique peptides':'3','Fasta headers':'P1 alpha [species];P2 beta [species]','id':'10',**{'LFQ intensity '+s:str(i+1) for i,s in enumerate(SAMPLES)},**{'Intensity '+s:'9999' for s in SAMPLES}}
        self.ace={'Proteins':'P1;P2','Leading proteins':'P2','Protein':'P2','Position':'22','Positions within proteins':'11;22','Amino acid':'K','Fasta headers':'P1 alpha [species];P2 beta [species]','Localization prob':'0.75','id':'20','Acetyl (K) Probabilities':'AK(1)R',**{'Intensity '+s:str(10*(i+1)) for i,s in enumerate(SAMPLES)},**{'Intensity '+s+'___1':'88888' for s in SAMPLES}}
        self.reference=self.root/'feature_table.txt';write_tsv(self.reference,['# feature','assembly','product_accession','symbol','name'],[{'# feature':'CDS','assembly':'GCF_1.1','product_accession':'P2','symbol':'gene2','name':'beta product'}])
        self.fasta=self.root/'search.fasta';self.fasta.write_text('>P1 alpha [species]\nAAAA\n>P2 beta [species]\nKKKK\n',encoding='utf-8')
        self.library=ResultsLibrary(self.root/'selected');self.write()
    def write(self,pro=None,ace=None):
        write_tsv(self.txt/'proteinGroups.txt',PH,pro or [self.pro]);write_tsv(self.txt/'Acetyl (K)Sites.txt',AH,ace or [self.ace])
    def run_import(self,options=None,mapping=None):
        with self.library.execution_scope(project='Q',dataset='joint',title='import'):
            return run_maxquant_import(str(self.txt),mapping,{'reference_file':str(self.reference),'fasta_file':str(self.fasta),**(options or {})})
    def rows(self,path,skip=0):
        b=load_workbook(path,read_only=True,data_only=True)
        try:return list(b.active.values)[skip:]
        finally:b.close()
    def test_detects_nested_folder_and_ignores_multiplicity_channels(self):
        info=inspect_maxquant(self.root/'source');self.assertEqual(info['samples'],SAMPLES)
        self.assertEqual(info['txt_dir'],str(self.txt));self.assertEqual(len(info['sample_mapping']),6)
    def test_exact_output_schemas_numeric_raw_order_and_site_position(self):
        result=self.run_import();pro=self.rows(result.run_dir/'pro.xlsx');ace=self.rows(result.run_dir/'ace.xlsx',1)
        self.assertEqual(pro[0][:4],('Protein accession','Protein description','Gene name','Unique peptides'))
        self.assertEqual(pro[1][:-1],('P2','beta [species]','gene2',3,4,5,6,1,2,3))
        self.assertEqual(ace[1][:-1],('P2',22,'K','beta [species]','gene2','AK(1)R',40,50,60,10,20,30))
        self.assertEqual(len(ace[0]),13);self.assertEqual(len(pro[0]),11)
        self.assertFalse(any('Normalized' in str(h) or 'P-value'==h or str(h).startswith('FC') for h in pro[0]+ace[0]))
        self.assertEqual(int(result.metrics['protein_multi_protein_rows']),1)
    def test_flags_and_probability_are_audited_with_inclusive_boundary(self):
        self.write(pro=[self.pro,{**self.pro,'id':'11','Reverse':'+'},{**self.pro,'id':'12','Potential contaminant':'+'},{**self.pro,'id':'13','Only identified by site':'+'}],ace=[self.ace,{**self.ace,'id':'21','Localization prob':'0.749'},{**self.ace,'id':'22','Reverse':'+'},{**self.ace,'id':'23','Potential contaminant':'+'}])
        result=self.run_import();self.assertEqual(result.metrics['protein_output'],'1');self.assertEqual(result.metrics['acetyl_output'],'1')
        with (result.run_dir/'整理明细.csv').open(encoding='utf-8-sig') as f:rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),8);self.assertEqual(sum(r['status']=='excluded' for r in rows),6)
        self.assertEqual(next(r for r in rows if r['maxquant_id']=='21')['reasons'],'low_localization_probability')
    def test_zero_and_blank_values_are_kept_and_reported(self):
        self.pro.update({'LFQ intensity '+s:('' if i==0 else '0') for i,s in enumerate(SAMPLES)});self.write()
        result=self.run_import();self.assertEqual(self.rows(result.run_dir/'pro.xlsx')[1][4:-1],(0,0,0,0,0,0))
        self.assertEqual(result.metrics['protein_all_zero_retained'],'1');self.assertEqual(result.metrics['protein_blank_intensities_as_zero'],'1')
    def test_disabling_contaminant_filter_really_retains_its_row(self):
        self.write(pro=[self.pro,{**self.pro,'Protein IDs':'CON__C1','Majority protein IDs':'CON__C1','Potential contaminant':'+','id':'11'}])
        result=self.run_import({'remove_contaminants':'false'})
        self.assertEqual(result.metrics['protein_output'],'2')
        self.assertIn('CON__C1',{r[0] for r in self.rows(result.run_dir/'pro.xlsx')[1:]})
    def test_wrong_search_fasta_fails_instead_of_silently_dropping_host_proteins(self):
        self.fasta.write_text('>unrelated Other protein\nAAAA\n',encoding='utf-8')
        with self.assertRaisesRegex(PipelineError,'不在所选搜索 FASTA'):self.run_import()
    def test_invalid_intensity_fails_instead_of_becoming_zero(self):
        for invalid in ('bad','-1','nan','inf'):
            with self.subTest(invalid=invalid):
                self.pro['LFQ intensity Con_1']=invalid;self.write()
                with self.assertRaises(PipelineError):self.run_import()
        self.assertTrue(all(t['status']=='failed' for t in self.library.list_tasks()))
    def test_old_experimental_workbook_is_not_an_annotation_reference(self):
        old=self.root/'pro.xlsx';old.write_bytes(b'not an allowed source')
        with self.assertRaisesRegex(PipelineError,'不能复用旧'):read_annotations(old)
    def test_reference_must_match_full_accession_and_does_not_strip_versions(self):
        write_tsv(self.reference,['# feature','product_accession','symbol'],[{'# feature':'CDS','product_accession':'P2.1','symbol':'gene2'}])
        self.assertEqual(read_annotations(self.reference).lookup('P2.2'),('','unmapped'))
    def test_conflicting_symbols_are_not_chosen_arbitrarily(self):
        write_tsv(self.reference,['# feature','product_accession','symbol'],[{'# feature':'CDS','product_accession':'P2','symbol':name} for name in ('one','two')])
        result=self.run_import();self.assertEqual(self.rows(result.run_dir/'pro.xlsx')[1][2],'P2')
        self.assertEqual(result.metrics['protein_gene_reference_ambiguous'],'1')
    def test_fasta_gene_tags_only_no_product_name_guess(self):
        self.fasta.write_text('>P1 oxidoreductase HTATIP2 [species]\nAA\n>P2 uncharacterized protein LOC12345 [species]\nAA\n',encoding='utf-8')
        records=fasta_annotations(self.fasta);self.assertEqual(records['P1'][0],'');self.assertEqual(records['P2'][0],'LOC12345')
        result=self.run_import({'reference_file':''});self.assertEqual(self.rows(result.run_dir/'pro.xlsx')[1][2],'LOC12345')
    def test_unmapped_records_keep_distinct_accessions(self):
        self.write(pro=[self.pro,{**self.pro,'Protein IDs':'P1','Majority protein IDs':'P1','id':'11'}])
        empty=self.root/'empty-reference.txt';write_tsv(empty,['# feature','product_accession','symbol'],[{'# feature':'CDS','product_accession':'P9','symbol':'other'}])
        result=self.run_import({'reference_file':str(empty)});rows=self.rows(result.run_dir/'pro.xlsx')[1:]
        self.assertEqual({r[2] for r in rows},{'P1','P2'})
    def test_site_fallback_aligns_position_to_representative_protein(self):
        self.ace['Position']='';self.write();result=self.run_import();self.assertEqual(self.rows(result.run_dir/'ace.xlsx',2)[0][1],22)
    def test_duplicate_protein_groups_do_not_duplicate_intensity(self):
        self.write(pro=[self.pro,{**self.pro,'id':'11'}])
        with self.assertRaisesRegex(PipelineError,'同一代表'):self.run_import()
    def test_sources_unchanged_complete_snapshots_and_single_selected_root(self):
        sources=list(self.txt.iterdir())+[self.reference,self.fasta];before={p:p.read_bytes() for p in sources}
        with patch('urllib.request.urlopen',side_effect=AssertionError('No online lookup')):result=self.run_import()
        self.assertTrue(result.run_dir.is_relative_to(self.root/'selected'));self.assertEqual(len(self.library.list_tasks()),1)
        self.assertTrue((result.run_dir/'source/search-fasta-headers.tsv').is_file())
        metadata=json.loads((result.run_dir/'import-settings.json').read_text(encoding='utf-8'))
        self.assertEqual(metadata['source_sha256']['search_fasta'],hashlib.sha256(before[self.fasta]).hexdigest())
        self.assertEqual(before,{p:p.read_bytes() for p in sources})
        self.assertTrue(all(not f['copied'] for r in self.library.list_tasks()[0]['records'] for f in r['files']))
    def test_protein_only_can_run_without_site_table(self):
        (self.txt/'Acetyl (K)Sites.txt').unlink();result=self.run_import({'mode':'protein'})
        self.assertTrue((result.run_dir/'pro.xlsx').is_file());self.assertFalse((result.run_dir/'ace.xlsx').exists())
    def test_unknown_samples_require_explicit_group_mapping(self):
        info={'samples':['A','B','C','D'],'sample_mapping':[{'experiment':s,'group':'exclude'} for s in 'ABCD'],'tables':{'protein':{'samples':list('ABCD')}}}
        with self.assertRaises(PipelineError):selected_samples(info,None,'protein')
        ordered,names=selected_samples(info,[SampleMap(s,'case' if s in 'AB' else 'control') for s in 'ABCD'],'protein')
        self.assertEqual(names,['SCRaV_1','SCRaV_2','Con_1','Con_2'])
        with self.assertRaisesRegex(PipelineError,'各三重复'):selected_samples(info,[SampleMap(s,'case' if s in 'AB' else 'control') for s in 'ABCD'],'acetyl')
    def test_cancelled_operation_does_not_return_successful_input(self):
        event=threading.Event();event.set()
        with self.library.execution_scope(project='Q',dataset='joint',title='cancel'):
            with self.assertRaisesRegex(PipelineError,'取消'):run_maxquant_import(str(self.txt),cancel_event=event)
    def test_gff_parent_gene_resolution_and_assembly_guard(self):
        gff=self.root/'annotation.gff';gff.write_text('##gff-version 3\n#!genome-build-accession NCBI_Assembly:GCF_1.1\nchr\tNCBI\tgene\t1\t20\t.\t+\t.\tID=g1;Name=geneX\nchr\tNCBI\tmRNA\t1\t20\t.\t+\t.\tID=t1;Parent=g1\nchr\tNCBI\tCDS\t1\t20\t.\t+\t0\tParent=t1;protein_id=P2;product=Some%20protein\n',encoding='utf-8')
        self.assertEqual(list(ncbi_annotations(gff,expected_assembly='GCF_1.1')),[('P2','geneX','Some protein')])
        with self.assertRaisesRegex(PipelineError,'assembly'):list(ncbi_annotations(gff,expected_assembly='GCF_2.1'))
    def test_preset_v4_roundtrip_and_v3_backward_compatibility(self):
        home=self.root/'presets';home.mkdir()
        current=presets.WorkflowPreset('from MQ',('maxquant_import',),'',{}, {},maxquant_settings={'localization_min':'0.9'})
        with patch.object(presets,'PRESETS_DIR',home):
            path=presets.save_preset(current)
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['schema_version'],presets.PRESET_SCHEMA_VERSION)
            loaded=presets.load_presets()[0];self.assertEqual(loaded.preparation_settings['dataset_options']['acetyl']['localization_min'],'0.9')
            old={'schema_version':3,'name':'legacy three','stages':['preprocess'],'design_file':'bundled:sample-design.csv','analysis':{'case_group':'SCRaV','control_group':'Con'},'plot':{}}
            (home/'old.json').write_text(json.dumps(old),encoding='utf-8')
            self.assertEqual({p.name for p in presets.load_presets()},{'from MQ','legacy three'})
    def test_preset_passes_generated_design_and_both_tables_to_existing_kernels(self):
        output=self.root/'fake';output.mkdir();centered=output/'pro_centered.xlsx';centered.touch()
        for name in ('pro.xlsx','ace.xlsx','sample-design.csv'):(output/name).touch()
        imported=RunResult(output,{'status':'complete','stage':'maxquant_import'},{},'')
        pre=RunResult(output,{'status':'complete'},{'中心化结果表':centered},'')
        ace=RunResult(output,{'status':'complete'},{},'')
        chart_data=output/'summary.csv';chart_data.write_text('group,count\nUp,1\nDown,2\n',encoding='utf-8')
        chart=RunResult(output,{'status':'complete','stage':'summary_bar'},{'柱状图数据':chart_data},'')
        preset=presets.WorkflowPreset('upstream',('maxquant_import','preprocess','acetyl'),'',{'case_group':'SCRaV','control_group':'Con'},{})
        with patch.object(presets,'RUNS_DIR',self.root/'batch-runs'),patch.object(presets,'run_preparation',return_value=imported),patch.object(presets,'run_preprocess',return_value=pre) as pp,patch.object(presets,'run_acetyl_preprocess',return_value=ace) as ap,patch.object(presets,'render_preprocess_summary',return_value=chart) as summary:
            batch=presets.run_batch(preset,[presets.BatchItem('new',maxquant_dir=str(self.txt))])
        self.assertEqual(batch.status,'complete',batch.log)
        self.assertEqual(pp.call_args.args[:2],(str(output/'pro.xlsx'),str(output/'sample-design.csv')))
        self.assertEqual(ap.call_args.args[:2],(str(output/'ace.xlsx'),str(centered)))
        self.assertEqual([call.args for call in summary.call_args_list],[(pre,'protein'),(ace,'acetyl')])

if __name__=='__main__':unittest.main()
