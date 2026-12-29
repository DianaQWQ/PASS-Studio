import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from core.business import Business, digest
from core.workflows import verify


class ReportTaskTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.b = Business(root, root, None)
        self.source = root / 'report.pg_matrix.tsv'
        self.source.write_text('fixture')
        self.files = {'source':str(self.source)}
        plugin = root / 'plugins/spectronaut-pass'
        cli = plugin / 'releases/v2.2.0/Report/cli.py'
        cli.parent.mkdir(parents=True)
        cli.touch()
        (plugin/'current.txt').write_text('v2.2.0')
        python = root / 'runtime/python312/python.exe'
        python.parent.mkdir(parents=True)
        python.touch()
        samples = [dict(column=n, name=n, group=n[0]) for n in ['C1','C2','P1','P2']]
        self.options = dict(case='P', control='C', groups=samples, fingerprint=digest(self.source),
                            fc=1.5, p=.05, species='Homo sapiens', test='welch', sig='bh_fdr')
        inspect = patch('core.report_task.invoke', return_value=dict(samples=samples, source_kind='diann_matrix',
                        total_proteins=100, species={}, species_options=[dict(latin='Homo sapiens')]))
        inspect.start()
        self.addCleanup(inspect.stop)

    def test_without_toolbox_config(self):
        plan = self.b.prepare_module('report', self.files, self.options)
        self.assertEqual(plan['options']['counts'], {'P':2, 'C':2})
        self.assertFalse(plan['options']['ppi'])
        self.assertEqual(plan['options']['enrichment'],'none')
        self.source.write_text('changed')
        with self.assertRaises(ValueError):
            verify(plan)

    def test_invalid_or_unconfirmed(self):
        for change in [dict(ppi=True),dict(enrichment='string'),dict(fc=1),dict(p=2),
                       dict(control='P'),dict(fingerprint='stale'),dict(groups=[])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.b.prepare_module('report', self.files, self.options | change)
