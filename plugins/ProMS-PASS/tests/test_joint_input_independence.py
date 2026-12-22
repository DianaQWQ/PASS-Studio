from pathlib import Path
import tempfile
import unittest
from app.graph_joint import _verify_inputs
from app.proteomics import PipelineError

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

    def test_missing_and_ambiguous_directories_are_explicit(self):
        with self.assertRaisesRegex(PipelineError,'absent'):
            _verify_inputs(self.root/'absent',self.acetyl)
        other=self.root/'other';other.mkdir();(other/'pro_DE.xlsx').touch()
        with self.assertRaisesRegex(PipelineError,'pro_DE.xlsx'):
            _verify_inputs(self.root,self.acetyl)
