from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from core.business import Business, save_json
from core.diann_task import settings, FLAGS
from core.workflows import schemas, verify


class DiaTasks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        plugin = root/'plugins'/'dia-nn-pass'
        self.install = plugin/'releases'/'v0.4.16'/'DIA-NN-PASS'
        (self.install/'python312').mkdir(parents=True)
        (self.install/'python312'/'python.exe').touch()
        (self.install/'engine.py').touch()
        (plugin/'current.txt').write_text('v0.4.16')
        (self.install/'config').mkdir()
        save_json(self.install/'profiles.json',[dict(id='global',name='global',kind='global',
                                                    misses=None,maxCharge=None,varMods=2)])
        save_json(self.install/'config'/'settings.json',dict(
            presetSettings={'global':{'options':{'cam':False}}}))
        self.b = Business(root,root,None)
        for name in ['test.raw','db.fa','diann.exe']:
            (root/name).write_text('fixture')
        self.files = dict(engine=str(root/'diann.exe'),fasta=str(root/'db.fa'),
                          samples=[str(root/'test.raw')],destination=str(root))
        profile = settings(root)['profiles'][0]
        self.opts = dict(profile='global',threads=2,**profile['params'],**profile['options'])

    def test_settings(self):
        self.assertIn('diann',[x['id'] for x in schemas()])
        self.assertFalse(self.opts['cam'])
        self.assertTrue(all(k in self.opts for k in FLAGS))

    def test_empty_protein_matrix(self):
        from core.diann_task import report_input
        summary = {'warnings':[]}
        matrix = self.root/'report.pg_matrix.tsv'
        matrix.write_text('Protein.Group\tSample\n')
        self.assertFalse(report_input(self.root,summary))
        self.assertTrue(summary['warnings'])
        matrix.write_text('Protein.Group\tSample\nA\t1\n')
        self.assertEqual(report_input(self.root,summary),str(matrix))

    def test_empty(self):
        with self.assertRaises(ValueError):
            self.b.prepare_module('diann',self.files | {'samples':[]},self.opts)

    @patch('core.diann_task.invoke',return_value={'task':{'contaminants':''}})
    def test_plan_requires_unchanged_inputs(self, mock):
        plan = self.b.prepare_module('diann',self.files,self.opts)
        self.assertFalse(Path(plan['output']).exists())
        self.assertEqual(plan['options']['config']['jobs'],1)
        verify(plan)
        (self.root/'test.raw').write_text('changed')
        with self.assertRaises(ValueError):
            self.b.execute(plan['id'])
