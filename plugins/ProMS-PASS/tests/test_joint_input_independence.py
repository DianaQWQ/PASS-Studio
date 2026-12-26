from pathlib import Path
import tempfile
import unittest
from hashlib import md5
from unittest.mock import patch
from app.graph_joint import _verify_inputs, composition_site_file
from app.proteomics import PipelineError, RunResult

class JointInputTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.protein=self.root/'protein';self.acetyl=self.root/'acetyl'
        self.protein.mkdir();self.acetyl.mkdir()
        (self.protein/'pro_DE.xlsx').touch();(self.protein/'pro_centered.xlsx').touch()
        (self.acetyl/'ace_pro_merged.xlsx').touch()

    def test_uses_excel_directories_without_any_records(self):
        for folder in (self.protein,self.acetyl):
            for name in ('run_info.tsv','task.json','analysis-data.json','protein-reuse.json'):
                (folder/name).write_text('invalid metadata',encoding='utf-8')
        pro,ace=_verify_inputs(self.protein,self.acetyl)
        self.assertEqual(pro.run_dir,self.protein);self.assertEqual(ace.run_dir,self.acetyl)

    def test_retains_task_root_selection_without_task_status(self):
        (self.root/'task.json').write_text('{"status":"failed"}')
        pro,ace=_verify_inputs(self.root,self.root)
        self.assertEqual(pro.run_dir,self.protein);self.assertEqual(ace.run_dir,self.acetyl)

    def test_composition_and_venn_find_only_their_required_protein_file(self):
        (self.protein/'pro_DE.xlsx').unlink()
        for kind in ('gene_venn','composition'):
            pro,ace=_verify_inputs(self.root,self.root,kind)
            self.assertEqual(pro.run_dir,self.protein)

    def test_composition_prefers_standalone_workbook_even_with_invalid_metadata(self):
        direct = self.acetyl / 'ace.xlsx'
        direct.touch()
        (self.acetyl / 'run_info.tsv').write_text('invalid')
        self.assertEqual(composition_site_file(self.acetyl), direct)

    def test_composition_uses_only_matching_recorded_sites(self):
        raw = self.root / 'original sites.xlsx'
        raw.write_bytes(b'sites')
        result = RunResult(self.acetyl, {'ace_input': str(raw), 'ace_md5': md5(b'sites').hexdigest()}, {}, '')
        with patch('app.acetylation.load_acetyl_preprocess_result', return_value=result):
            self.assertEqual(composition_site_file(self.acetyl), raw)
            raw.write_bytes(b'changed')
            with self.assertRaisesRegex(PipelineError, 'ace.xlsx'):
                composition_site_file(self.acetyl)

    def test_composition_rejects_missing_sites_without_verified_result(self):
        with self.assertRaisesRegex(PipelineError, 'ace.xlsx'):
            composition_site_file(self.acetyl)

    def test_missing_and_ambiguous_directories_are_explicit(self):
        with self.assertRaisesRegex(PipelineError,'absent'):
            _verify_inputs(self.root/'absent',self.acetyl)
        other=self.root/'other';other.mkdir();(other/'pro_DE.xlsx').touch()
        with self.assertRaisesRegex(PipelineError,'pro_DE.xlsx'):
            _verify_inputs(self.root,self.acetyl)
