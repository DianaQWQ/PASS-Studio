"""Annotation retirement must not break current workflows or historical files."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from openpyxl import Workbook
from app import presets,david_analysis
from app.legacy_results import load_legacy_annotation_result
from app.module_contracts import module_catalog
from app.proteomics import PipelineError


class AnnotationRetirementTests(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)

    def preset_file(self,stages):
        raw={'schema_version':5,'name':'historical preset','stages':stages,'design_file':'',
             'analysis':{},'plot':{},'annotation_settings':{'dataset':'protein','species':'Siniperca chuatsi','taxonomy_id':'119488'},
             'david_settings':{'dataset':'protein','direction':'down','species':'Siniperca chuatsi','id_type':'ENTREZ_GENE_ID'}}
        file=self.root/'preset.json';file.write_text(json.dumps(raw),encoding='utf-8')
        return file

    def legacy(self):
        folder=self.root/'historical';folder.mkdir()
        original=self.root/'original.xlsx';original.write_bytes(b'original unchanged snapshot')
        (folder/'source').mkdir();(folder/'source/original.xlsx').write_bytes(original.read_bytes())
        book=Workbook(write_only=True)
        for name in ('All','Up','Down'):
            sheet=book.create_sheet(name)
            sheet.append(('Protein accession','Protein description','Gene name','Gene name annotated','NCBI GeneID','Annotation status'))
            sheet.append(('XP_1.1','protein [Siniperca chuatsi]','LOC101','geneA','101','confirmed'))
            sheet.append(('XP_2.1','protein [Siniperca chuatsi]','LOC102','LOC102','102','unverified_id'))
        book.save(folder/'annotated_results.xlsx')
        (folder/'annotation_audit.csv').write_text('audit',encoding='utf-8')
        (folder/'reference.csv').write_text('reference',encoding='utf-8')
        sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        metrics={'stage':'gene-annotation','status':'complete','dataset':'protein','species':'Siniperca chuatsi',
                 'source_workbook':str(original),'source_snapshot':'source/original.xlsx','source_sha256':sha(original),
                 'annotated_workbook_sha256':sha(folder/'annotated_results.xlsx'),
                 'audit_sha256':sha(folder/'annotation_audit.csv'),'reference_sha256':sha(folder/'reference.csv'),
                 'up_sheet':'Up','down_sheet':'Down'}
        with (folder/'run_info.tsv').open('w',encoding='utf-8-sig',newline='') as h:
            writer=csv.writer(h,delimiter='\t');writer.writerow(('key','value'));writer.writerows(metrics.items())
        return folder

    def test_module_runner_contract_and_engine_files_are_removed(self):
        self.assertNotIn('gene_annotation',presets.STAGES)
        self.assertNotIn('gene_annotation',{item.key for item in module_catalog()})
        self.assertFalse(hasattr(presets,'run_gene_annotation'))
        repo=Path(presets.__file__).parents[1]
        for name in ('gene_annotation.py','gene_annotation_ui.py','gene_reference.py'):
            self.assertFalse((repo/'app'/name).exists())

    def test_old_preset_migrates_in_memory_without_rewriting_file(self):
        file=self.preset_file(['gene_annotation','david_enrichment']);before=file.read_bytes()
        with patch.object(presets,'PRESETS_DIR',self.root):old=presets.load_presets()[0]
        self.assertEqual(old.stages,('david_enrichment',))
        self.assertEqual(old.david_settings['id_type'],'REFSEQ_PROTEIN')
        self.assertIn('已移除',old.migration_note)
        self.assertEqual(presets.stage_required_inputs(presets.STAGES['david_enrichment'],old),('preprocess_dir',))
        self.assertEqual(file.read_bytes(),before)

    def test_retired_only_preset_is_visible_but_cannot_run(self):
        file=self.preset_file(['gene_annotation']);before=file.read_bytes()
        with patch.object(presets,'PRESETS_DIR',self.root):old=presets.load_presets()[0]
        self.assertEqual(old.stages,())
        with patch.object(presets,'RUNS_DIR',self.root/'runs'):
            with self.assertRaisesRegex(PipelineError,'至少选择一个模块'):
                presets.run_batch(old,[presets.BatchItem('one')])
        self.assertTrue(all(p.suffix==".log" for p in (self.root/'runs').rglob("*") if p.is_file()))
        self.assertEqual(file.read_bytes(),before)

    def test_unrelated_empty_preset_remains_invalid(self):
        self.preset_file([])
        with patch.object(presets,'PRESETS_DIR',self.root):
            with self.assertRaisesRegex(PipelineError,'至少选择一个模块'):presets.load_presets()

    def test_historical_verified_geneid_still_prepares_readonly_without_network(self):
        folder=self.legacy();before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        load_legacy_annotation_result(folder)
        with patch.object(david_analysis,'RUNS_DIR',self.root/'runs'),patch.object(david_analysis,'DavidSOAPClient') as network:
            result=david_analysis.run_david_analysis(folder,'protein','down','Siniperca chuatsi','',prepare_only=True,
                                                    id_type='ENTREZ_GENE_ID',background_mode='source')
            network.assert_not_called()
        self.assertEqual(result.metrics['submitted_genes'],'1')
        self.assertEqual(result.metrics['unverified_annotation_rows'],'1')
        self.assertTrue(all(Path(name).read_bytes()==data for name,data in before.items()))

    def test_historical_hash_gate_is_preserved(self):
        folder=self.legacy()
        (folder/'reference.csv').write_text('changed',encoding='utf-8')
        with self.assertRaisesRegex(PipelineError,'校验失败'):load_legacy_annotation_result(folder)


class AnnotationRetirementUITests(unittest.TestCase):
    def setUp(self):
        import app.main as main
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        patcher=patch.object(main,'RUNS_DIR',self.root/'runs');patcher.start();self.addCleanup(patcher.stop)
        self.app=main.ProMSApp();self.app.withdraw();self.addCleanup(self.app.destroy)

    def test_no_navigation_buttons_or_preset_controls_remain(self):
        self.assertNotIn('annotation',self.app.nav_buttons)
        self.assertFalse(hasattr(self.app,'annotation_panel'))
        self.app._show_page('preprocess')
        self.assertFalse(hasattr(self.app,'annotation_button'))
        self.app._show_page('presets')
        self.assertNotIn('gene_annotation',self.app.preset_panel.stage_vars)
        state=self.app.capture_workspace()
        self.assertNotIn('annotation',state)
        self.assertNotIn('annotation',state['presets'])
        self.assertNotIn('gene_annotation_dir_var',state['inputs'])

    def test_old_project_restores_without_removed_page_or_controls(self):
        state=self.app.capture_workspace()
        state.update(current_page='annotation',annotation={'species':'Siniperca chuatsi'})
        state['inputs']['gene_annotation_dir_var']='historical-only'
        warnings=self.app.apply_workspace(state)
        self.assertEqual(self.app.current_page,'overview')
        self.assertTrue(any('LOC注释模块已移除' in item for item in warnings))
        self.assertFalse(hasattr(self.app,'annotation_panel'))


if __name__=='__main__':unittest.main()
