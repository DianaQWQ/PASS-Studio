"""Regression checks for result folders, sparse XLSX and DAVID species gates."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from openpyxl import Workbook
from app import david_analysis as d
from app.david_inputs import _description_species
from app.input_import import ImportPlan, SampleColumn, mapped_rows, inspect_plan
from app.proteomics import PipelineError, load_preprocess_result
from app.result_sources import resolve_result_dir


class CompatibilityCoreTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)

    def manifest(self, folder, **values):
        folder.mkdir(parents=True,exist_ok=True)
        with (folder/'run_info.tsv').open('w',encoding='utf-8-sig',newline='') as h:
            w=csv.writer(h,delimiter='\t'); w.writerow(('key','value')); w.writerows(values.items())

    def protein(self, rows, *, down=None):
        folder=self.root/'task/完整结果/preprocess';folder.mkdir(parents=True)
        (folder.parent.parent/'task.json').write_text(json.dumps({'status':'complete'}),encoding='utf-8')
        book=Workbook(write_only=True)
        for name,items in (('All',rows),('Up',rows),('Down',down or rows)):
            sheet=book.create_sheet(name)
            sheet.append(('Protein accession','Protein description','Gene name'))
            for row in items:sheet.append(row)
        output=folder/'pro_DE.xlsx';book.save(output)
        (folder/'pro_centered.xlsx').write_bytes(b'fixture')
        self.manifest(folder,status='complete',stage='preprocess',
                      pro_DE_md5=hashlib.md5(output.read_bytes()).hexdigest())
        return folder

    def prepare(self, source, **kwargs):
        with patch.object(d,'RUNS_DIR',self.root/'runs'), patch.object(d,'DavidSOAPClient') as client:
            result=d.run_david_analysis(source,'protein','down','Siniperca chuatsi','',
                prepare_only=True,id_type=kwargs.pop('id_type','REFSEQ_PROTEIN'),
                background_mode='source',**kwargs)
            client.assert_not_called()
            return result

    def test_fasta_source_labels_and_rejected_ids_do_not_change_species(self):
        fish=('XP_1.1','protein [Siniperca chuatsi]','gene1')
        folder=self.protein([fish,('SCRav_102R','viral protein [custom SCRav.fasta]','SCRav_102R'),
                                  ('bad_id','unrelated rejected ID [Homo sapiens]','bad')],down=[fish])
        before=(folder/'pro_DE.xlsx').read_bytes()
        result=self.prepare(folder.parent.parent)
        self.assertEqual(result.metrics['submitted_genes'],'1')
        self.assertEqual(result.metrics['background_ids'],'1')
        self.assertIn('invalid_refseq',result.files['背景检查 CSV'].read_text(encoding='utf-8-sig'))
        self.assertEqual((folder/'pro_DE.xlsx').read_bytes(),before)

    def test_symbol_mode_ignores_provenance_label_without_dropping_quantified_rows(self):
        rows=[('XP_1.1','protein [Siniperca chuatsi]','gene1'),
              ('SCRav_102R','viral protein [custom SCRav.fasta]','SCRav_102R')]
        folder=self.protein(rows)
        result=self.prepare(folder,id_type='OFFICIAL_GENE_SYMBOL')
        self.assertEqual(result.metrics['submitted_genes'],'2')
        self.assertEqual(result.metrics['background_ids'],'2')

    def test_real_mixed_species_remain_blocked_before_network(self):
        folder=self.protein([('XP_1','a [Siniperca chuatsi]','gene1'),
                             ('NP_2','b [Homo sapiens]','gene2')])
        with patch.object(d,'DavidSOAPClient') as client:
            with self.assertRaisesRegex(PipelineError,'多个物种'):self.prepare(folder)
            client.assert_not_called()

    def test_excluded_loc_rows_do_not_supply_species(self):
        fish=('XP_1','a [Siniperca chuatsi]','gene1')
        folder=self.protein([fish,('NP_2','b [Homo sapiens]','LOC2')],down=[fish])
        result=self.prepare(folder,loc_policy='exclude')
        self.assertEqual(result.metrics['background_ids'],'1')

    def test_sparse_missing_gene_is_audited_instead_of_index_error(self):
        folder=self.protein([('XP_1','a [Siniperca chuatsi]','gene1'),
                             ('XP_2','b [Siniperca chuatsi]',None)])
        result=self.prepare(folder,id_type='OFFICIAL_GENE_SYMBOL')
        self.assertEqual(result.metrics['missing_rows'],'1')
        self.assertEqual(result.metrics['submitted_genes'],'1')

    def test_species_parser_distinguishes_taxa_from_provenance(self):
        for label in ('custom SCRav.fasta','database','some protein','Siniperca_chuatsi'):
            self.assertEqual(_description_species('text ['+label+']'),'')
        self.assertEqual(_description_species('protein [Siniperca chuatsi]'),'Siniperca chuatsi')
        self.assertEqual(_description_species('protein [Gallus gallus]'),'Gallus gallus')

    def test_outer_task_and_complete_folder_resolve_same_verified_run(self):
        folder=self.protein([('XP_1','a [Siniperca chuatsi]','g')])
        for candidate in (folder,folder.parent,folder.parent.parent):
            self.assertEqual(load_preprocess_result(candidate).run_dir,folder)

    def test_ambiguous_results_are_not_automatically_chosen(self):
        folder=self.protein([('XP_1','a [Siniperca chuatsi]','g')])
        self.manifest(folder.parent/'second',status='complete',stage='preprocess')
        with self.assertRaisesRegex(PipelineError,'多个可用结果'):
            load_preprocess_result(folder.parent.parent)

    def test_failed_task_and_direct_incomplete_run_cannot_be_bypassed(self):
        folder=self.protein([('XP_1','a [Siniperca chuatsi]','g')])
        task=folder.parent.parent
        (task/'task.json').write_text(json.dumps({'status':'failed'}),encoding='utf-8')
        with self.assertRaisesRegex(PipelineError,'尚未完整完成'):load_preprocess_result(task)
        self.manifest(folder,status='failed',stage='preprocess')
        self.manifest(folder/'nested',status='complete',stage='preprocess')
        with self.assertRaisesRegex(PipelineError,'未标记为 complete'):load_preprocess_result(folder)

    def test_resolver_does_not_reuse_snapshots_or_other_task_roots(self):
        folder=self.root/'root';folder.mkdir()
        self.manifest(folder/'source/snapshot',status='complete',stage='preprocess')
        self.manifest(folder/'other-task/run',status='complete',stage='preprocess')
        (folder/'other-task/task.json').write_text('{"status":"complete"}',encoding='utf-8')
        self.assertEqual(resolve_result_dir(folder,('preprocess',)),folder)

    def test_outer_task_still_rejects_changed_differential_workbook(self):
        folder=self.protein([('XP_1','a [Siniperca chuatsi]','g')])
        with (folder/'pro_DE.xlsx').open('ab') as h:h.write(b'changed')
        with self.assertRaisesRegex(PipelineError,'发生变化'):self.prepare(folder.parent.parent)

    def test_import_sparse_trailing_intensity_retains_missing_semantics(self):
        path=self.root/'protein.xlsx';book=Workbook(write_only=True);sheet=book.create_sheet('Sheet1')
        header=['Protein accession','Protein description','Gene name','Unique peptides']
        samples=tuple(SampleColumn('LFQ intensity '+g+'_'+str(i),g+'_'+str(i),g)
                      for g in ('SCRaV','Con') for i in (1,2,3))
        sheet.append(header+[s.column for s in samples])
        sheet.append(['P1','protein','gene1',2,1,2,3,4,5,None]);book.save(path)
        before=path.read_bytes()
        plan=ImportPlan('protein',str(path),'Sheet1',1,{key:key for key in header},samples,'SCRaV','Con')
        values=list(mapped_rows(plan))
        self.assertEqual(values[0][2],[1,2,3,4,5,None])
        quality=inspect_plan(plan)
        self.assertEqual(quality['raw_rows_meeting_nonzero_rule'],1)
        self.assertEqual(quality['samples'][-1]['missing'],1)
        self.assertEqual(path.read_bytes(),before)


if __name__=='__main__':unittest.main()
