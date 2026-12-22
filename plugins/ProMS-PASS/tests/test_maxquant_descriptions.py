"""Complete selected-FASTA descriptions survive MaxQuant header truncation."""
import hashlib
import unittest

try:
    from tests import test_maxquant_import as fixtures
except ImportError:
    import test_maxquant_import as fixtures


class MaxQuantDescriptionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MaxQuantTests(
            'test_exact_output_schemas_numeric_raw_order_and_site_position')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_selected_fasta_restores_full_description_for_actual_representative(self):
        f = self.fixture
        complete = 'guanine nucleotide-binding protein G(i) subunit alpha-1 [Siniperca chuatsi]'
        f.fasta.write_text('>P1 different first candidate [Siniperca chuatsi]\nAAAA\n'
                           '>P2 ' + complete + '\nKKKK\n'
                           '>P2.9 different accession version [Danio rerio]\nVVVV\n',
                           encoding='utf-8')
        # The chosen representative is P2 although the candidate/header order starts at P1.
        truncated = 'P1 different first candidate [Siniperca chuatsi];P2 ' + complete[:-15]
        f.write(pro=[{**f.pro, 'Fasta headers': truncated}],
                ace=[{**f.ace, 'Fasta headers': truncated}])
        sources = [f.fasta, f.reference, *f.txt.iterdir()]
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
        result = f.run_import()
        pro = f.rows(result.run_dir / 'pro.xlsx')[1]
        ace = f.rows(result.run_dir / 'ace.xlsx', 2)[0]
        self.assertEqual(pro[:4], ('P2', complete, 'gene2', 3))
        self.assertEqual(ace[:6], ('P2', 22, 'K', complete, 'gene2', 'AK(1)R'))
        self.assertEqual(pro[4:-1], (4, 5, 6, 1, 2, 3))
        self.assertEqual(ace[6:-1], (40, 50, 60, 10, 20, 30))
        self.assertEqual(before, {path: hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in sources})

    def test_maxquant_fallback_keeps_representative_description_when_fasta_is_unavailable(self):
        f = self.fixture
        expected = 'representative fallback [Siniperca chuatsi]'
        headers = 'P1 first candidate [Danio rerio];P2 ' + expected
        f.write(pro=[{**f.pro, 'Fasta headers': headers}],
                ace=[{**f.ace, 'Fasta headers': headers}])
        # Both no selected FASTA and a matching entry without a description use MQ.
        for fasta in ('', str(f.fasta)):
            with self.subTest(fasta_selected=bool(fasta)):
                f.fasta.write_text('>P1 unrelated first candidate\nAAAA\n>P2\nKKKK\n',
                                   encoding='utf-8')
                result = f.run_import({'fasta_file': fasta})
                self.assertEqual(f.rows(result.run_dir / 'pro.xlsx')[1][0:2],
                                 ('P2', expected))
                self.assertEqual(f.rows(result.run_dir / 'ace.xlsx', 2)[0][0:4],
                                 ('P2', 22, 'K', expected))


if __name__ == '__main__':
    unittest.main()
