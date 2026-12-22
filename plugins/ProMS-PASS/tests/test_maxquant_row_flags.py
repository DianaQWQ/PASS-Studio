"""Integration checks for row-level MaxQuant exclusion flags."""
import csv
import json
import unittest

try:
    from tests import test_maxquant_import as fixtures
except ImportError:
    import test_maxquant_import as fixtures
from app.maxquant_import import _flags, settings


class MaxQuantRowFlagTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MaxQuantTests('test_exact_output_schemas_numeric_raw_order_and_site_position')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_unflagged_rows_are_never_removed_by_accession_prefixes(self):
        for field in ('Protein IDs', 'Proteins'):
            for members in ('P1;REV__R1', 'P1;CON__C1', 'P1;REV__R1;CON__C1',
                            'REV__R1', 'CON__C1', 'REV__R1;CON__C1', ''):
                with self.subTest(field=field, members=members):
                    self.assertEqual(_flags({field: members}, settings(), field == 'Protein IDs'), [])

    def test_mixed_candidates_retain_primary_values_in_both_workbooks(self):
        f = self.fixture
        f.write(pro=[{**f.pro, 'Protein IDs': 'P1;P2;REV__R1;CON__C1'}],
                ace=[{**f.ace, 'Proteins': 'P1;P2;REV__R1;CON__C1'}])
        result = f.run_import()
        self.assertEqual(f.rows(result.run_dir / 'pro.xlsx')[1][:-1],
                         ('P2', 'beta [species]', 'gene2', 3, 4, 5, 6, 1, 2, 3))
        self.assertEqual(f.rows(result.run_dir / 'ace.xlsx', 2)[0][:-1],
                         ('P2', 22, 'K', 'beta [species]', 'gene2', 'AK(1)R', 40, 50, 60, 10, 20, 30))
        with (result.run_dir / '整理明细.csv').open(encoding='utf-8-sig') as stream:
            rows = list(csv.DictReader(stream))
        self.assertTrue(all(row['status'] == 'kept' for row in rows))
        self.assertTrue(all(row['all_proteins'] == 'P1;P2;REV__R1;CON__C1' for row in rows))
        policy = json.loads((result.run_dir / 'import-settings.json').read_text(encoding='utf-8'))
        self.assertIn('candidate REV__/CON__ prefixes never exclude', policy['flag_filter_policy'])
        self.assertIn('只按本行', result.log)

    def test_flagged_mixed_rows_are_excluded_and_audited(self):
        f = self.fixture
        f.write(pro=[f.pro, {**f.pro, 'id': '11', 'Protein IDs': 'P1;CON__C1',
                            'Potential contaminant': '+'},
                           {**f.pro, 'id': '12', 'Protein IDs': 'P1;REV__R1', 'Reverse': '+'}],
                ace=[f.ace, {**f.ace, 'id': '21', 'Proteins': 'P1;CON__C1',
                            'Potential contaminant': '+'},
                           {**f.ace, 'id': '22', 'Proteins': 'P1;REV__R1', 'Reverse': '+'}])
        result = f.run_import()
        self.assertEqual(result.metrics['protein_output'], '1')
        self.assertEqual(result.metrics['acetyl_output'], '1')
        with (result.run_dir / '整理明细.csv').open(encoding='utf-8-sig') as stream:
            rows = {row['maxquant_id']: row for row in csv.DictReader(stream)}
        for identifier, reason in (('11', 'contaminant'), ('12', 'reverse'), ('21', 'contaminant'), ('22', 'reverse')):
            self.assertEqual(rows[identifier]['status'], 'excluded')
            self.assertEqual(rows[identifier]['reasons'], reason)

    def test_decoy_column_without_reverse_filters_both_primary_tables(self):
        f = self.fixture
        fixtures.write_tsv(f.txt / 'proteinGroups.txt',
                           ['Decoy' if key == 'Reverse' else key for key in fixtures.PH],
                           [f.pro, {**f.pro, 'id': '11', 'Decoy': '+'}])
        fixtures.write_tsv(f.txt / 'Acetyl (K)Sites.txt',
                           ['Decoy' if key == 'Reverse' else key for key in fixtures.AH],
                           [f.ace, {**f.ace, 'id': '21', 'Decoy': '+', 'Proteins': ''}])
        result = f.run_import()
        self.assertEqual(result.metrics['protein_output'], '1')
        self.assertEqual(result.metrics['acetyl_output'], '1')
        self.assertEqual(result.metrics['protein_excluded_reverse'], '1')
        self.assertEqual(result.metrics['acetyl_excluded_reverse'], '1')
        self.assertEqual(f.rows(result.run_dir / 'pro.xlsx')[1][:-1],
                         ('P2', 'beta [species]', 'gene2', 3, 4, 5, 6, 1, 2, 3))
        self.assertEqual(f.rows(result.run_dir / 'ace.xlsx', 2)[0][:-1],
                         ('P2', 22, 'K', 'beta [species]', 'gene2', 'AK(1)R', 40, 50, 60, 10, 20, 30))
        with (result.run_dir / '整理明细.csv').open(encoding='utf-8-sig') as stream:
            audit = {row['maxquant_id']: row for row in csv.DictReader(stream)}
        self.assertEqual(audit['11']['reasons'], 'reverse')
        self.assertEqual(audit['21']['reasons'], 'reverse')

    def test_either_explicit_decoy_flag_wins_without_double_counting(self):
        for flags in ({'Decoy': '+'}, {'Reverse': '', 'Decoy': '+'},
                      {'Reverse': '+', 'Decoy': ''}, {'Reverse': '+', 'Decoy': '+'}):
            for protein in (True, False):
                with self.subTest(flags=flags, protein=protein):
                    self.assertEqual(_flags(flags, settings(), protein), ['reverse'])
                    self.assertEqual(_flags(flags, settings({'remove_reverse': 'false'}), protein), [])
        self.assertEqual(_flags({'Reverse': '', 'Decoy': '', 'Protein IDs': 'REV__R1'},
                                settings(), True), [])

    def test_disabling_reverse_filter_retains_valid_decoy_flagged_primary_rows(self):
        f = self.fixture
        fixtures.write_tsv(f.txt / 'proteinGroups.txt', [*fixtures.PH, 'Decoy'],
                           [f.pro, {**f.pro, 'id': '11', 'Majority protein IDs': 'P1', 'Decoy': '+'}])
        fixtures.write_tsv(f.txt / 'Acetyl (K)Sites.txt', [*fixtures.AH, 'Decoy'],
                           [f.ace, {**f.ace, 'id': '21', 'Protein': 'P1',
                                    'Leading proteins': 'P1', 'Position': '11', 'Decoy': '+'}])
        result = f.run_import({'remove_reverse': 'false'})
        self.assertEqual(result.metrics['protein_output'], '2')
        self.assertEqual(result.metrics['acetyl_output'], '2')

    def test_unflagged_all_prefix_groups_are_retained_as_requested(self):
        f = self.fixture
        for i, accession in enumerate(('REV__R1', 'CON__C1', 'REV__R2')):
            with self.subTest(accession=accession):
                members = accession + (';CON__C2' if i == 2 else '')
                f.write(pro=[{**f.pro, 'Protein IDs': members, 'Majority protein IDs': accession}],
                        ace=[{**f.ace, 'Proteins': members, 'Protein': accession,
                              'Leading proteins': accession, 'Position': '22'}])
                result = f.run_import()
                self.assertEqual(result.metrics['protein_output'], '1')
                self.assertEqual(result.metrics['acetyl_output'], '1')
                self.assertEqual(f.rows(result.run_dir / 'pro.xlsx')[1][0], accession)
                self.assertEqual(f.rows(result.run_dir / 'ace.xlsx', 2)[0][0], accession)

    def test_filter_switches_and_legacy_contaminant_column_remain_independent(self):
        for protein in (False, True):
            for reverse in (False, True):
                for contaminant in (False, True):
                    options = settings({'remove_reverse': str(reverse).lower(), 'remove_contaminants': str(contaminant).lower()})
                    row = {'Reverse': '+', 'Potential contaminant': '+', 'Protein IDs': 'P1', 'Proteins': 'P1'}
                    self.assertEqual(_flags(row, options, protein),
                                     (['reverse'] if reverse else []) + (['contaminant'] if contaminant else []))
        self.assertEqual(_flags({'Contaminant': '+'}, settings(), True), ['contaminant'])

    def test_other_quality_gates_still_apply_to_unflagged_mixed_rows(self):
        f = self.fixture
        f.write(pro=[f.pro, {**f.pro, 'id': '11', 'Protein IDs': 'P1;CON__C1',
                            'Majority protein IDs': 'P1', 'Only identified by site': '+'}],
                ace=[f.ace, {**f.ace, 'id': '21', 'Proteins': 'P1;CON__C1',
                            'Protein': 'P1', 'Position': '11', 'Localization prob': '0.749'}])
        result = f.run_import()
        self.assertEqual(result.metrics['protein_output'], '1')
        self.assertEqual(result.metrics['acetyl_output'], '1')
        self.assertEqual(result.metrics['protein_excluded_only_identified_by_site'], '1')
        self.assertEqual(result.metrics['acetyl_excluded_low_localization_probability'], '1')


if __name__ == '__main__':
    unittest.main()
