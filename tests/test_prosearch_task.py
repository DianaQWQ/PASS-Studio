import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core.business import Business
from core.prosearch_task import sample_rows, check_manifest, export_targets


class SearchTasks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root/'sample.raw').write_bytes(b'raw')
        manifest = self.root/'sample.fp-manifest'
        manifest.write_text('sample.raw\tWT\t1\tDDA\n')
        self.rows = sample_rows(manifest)

    def test_manifest(self):
        self.assertEqual(check_manifest(self.rows)[0]['experiment'],'WT')
        with self.assertRaises(ValueError):
            check_manifest(self.rows*2)
        with self.assertRaises(ValueError):
            check_manifest([dict(self.rows[0],experiment='../out')])

    def test_preflight(self):
        root = self.root
        for path in ('lib/fragpipe-24.0.jar','jre/bin/java.exe','db.fasta'):
            (root/path).parent.mkdir(parents=True,exist_ok=True)
            (root/path).write_text('>sample\nPEPTIDE\n')
        b = Business(root,root,None)
        files = dict(installation=str(root),output_parent=str(root),fasta=str(root/'db.fasta'))
        options = dict(samples=self.rows,preset='peptidomics',threads=1,ram=1,dry_run=True)
        plan = b.prepare_module('prosearch',files,options)
        self.assertTrue(plan['options']['dry_run'])
        self.assertFalse(Path(plan['output']).exists())
        self.assertEqual(plan['search_preview']['params']['msfragger.num_enzyme_termini'],'0')
        (root/'db.fasta').write_text('>changed\nTEST\n')
        with self.assertRaises(ValueError):
            b.execute(plan['id'])

    def test_target_tables(self):
        root = self.root
        peptides = root/'peptides.csv'
        peptides.write_text('Sequence,Charge\nPEPTIDE,2\n')
        ions = root/'combined_ion.tsv'
        ions.write_text('Peptide Sequence\tModified Sequence\tM/Z\tCharge\tA Apex Retention Time\tA Apex Ion Mobility\nPEPTIDE\t\t400\t2\t80\t1.1\n')
        plan = dict(files=dict(peptides=str(peptides),ions=str(ions)))
        export_targets(root,plan)
        self.assertEqual(plan['target_summary']['ions'],1)
        self.assertIn('Gene',(root/'result/targets-full.csv').read_text(encoding='utf8'))
        self.assertNotIn('Gene',(root/'result/targets-instrument.csv').read_text(encoding='utf8'))
