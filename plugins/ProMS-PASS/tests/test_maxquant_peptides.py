"""Public-entry integration checks for evidence-level peptide workbook exports."""
from itertools import zip_longest
import hashlib
import threading
import unittest
from unittest.mock import patch

from openpyxl import load_workbook

try:
    from tests import test_maxquant_import as fixtures
except ImportError:
    import test_maxquant_import as fixtures
from app.maxquant_import import SampleMap
from app.proteomics import PipelineError


DETAIL_HEADER = (
    'ID', 'Sequence', 'Length', 'Modifications', 'Modified sequence',
    'Protein accession', 'Protein description', 'Gene name (reference)', 'Charge', 'm/z',
    'Mass error [ppm]', 'PEP', 'Score', 'Experiment', 'Intensity',
    'Unique (Groups)', 'Unique (Proteins)', 'All protein accessions',
    'Leading proteins', 'Leading razor protein', 'Protein group IDs',
    'Peptide ID', 'Raw file', 'Source experiment', 'Acetyl (K)',
    'Acetyl (K) Probabilities', 'Source row', 'Protein accession source',
    'Type', '鉴定方式', '修饰序列空缺原因',
)
EVIDENCE_HEADER = (
    'id', 'Sequence', 'Length', 'Modifications', 'Modified sequence',
    'Proteins', 'Leading proteins', 'Leading razor protein', 'Charge', 'm/z',
    'Mass error [ppm]', 'PEP', 'Score', 'Experiment', 'Intensity',
    'Protein group IDs', 'Peptide ID', 'Raw file', 'Acetyl (K)',
    'Acetyl (K) Probabilities', 'Reverse', 'Potential contaminant', 'Type',
)
PEPTIDE_HEADER = ('id', 'Sequence', 'Unique (Groups)', 'Unique (Proteins)')


class MaxQuantPeptideTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.MaxQuantTests(
            'test_exact_output_schemas_numeric_raw_order_and_site_position')
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.txt = self.fixture.txt
        self.library = self.fixture.library
        self.evidence = {
            'id': '7', 'Sequence': 'AAKR', 'Length': '4',
            'Modifications': 'Acetyl (K)', 'Modified sequence': '_AAK(ac)R_',
            'Proteins': 'P1;P2', 'Leading proteins': 'P1;P2',
            'Leading razor protein': 'P2', 'Charge': '2', 'm/z': '432.1',
            'Mass error [ppm]': '-1.25', 'PEP': '0.001', 'Score': '123.4',
            'Experiment': 'Con_1', 'Intensity': '12345.5',
            'Protein group IDs': '10;11', 'Peptide ID': '9',
            'Raw file': 'run_one', 'Acetyl (K)': '1',
            'Acetyl (K) Probabilities': 'AAK(0.9)R',
        }
        self.peptide = {
            'id': '9', 'Sequence': 'AAKR',
            'Unique (Groups)': 'yes', 'Unique (Proteins)': 'no',
        }
        self.write_details()

    def write_details(self, rows=None, peptides=None,
                      evidence_header=EVIDENCE_HEADER,
                      peptide_header=PEPTIDE_HEADER):
        fixtures.write_tsv(self.txt / 'evidence.txt', evidence_header,
                           [self.evidence] if rows is None else rows)
        fixtures.write_tsv(self.txt / 'peptides.txt', peptide_header,
                           [self.peptide] if peptides is None else peptides)

    def run_import(self, options=None, mapping=None):
        return self.fixture.run_import(options, mapping)

    def workbook(self, result, name):
        book = load_workbook(result.run_dir / name, read_only=True,
                             data_only=False)
        try:
            return {sheet.title: list(sheet.values) for sheet in book}
        finally:
            book.close()

    def details(self, result, name='pro.xlsx'):
        sheets = self.workbook(result, name)
        rows = []
        for title, values in sheets.items():
            if title.startswith('Peptide_quant'):
                self.assertEqual(values[0], DETAIL_HEADER)
                rows.extend(dict(zip_longest(DETAIL_HEADER, row)) for row in values[1:])
        self.assertIn('Peptide_quant', sheets)
        return rows

    def test_both_workbooks_preserve_first_part_and_append_raw_evidence(self):
        paths = [self.txt / name for name in
                 ('evidence.txt', 'peptides.txt', 'proteinGroups.txt',
                  'Acetyl (K)Sites.txt')]
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest()
                  for path in paths}
        result = self.run_import()
        pro = self.workbook(result, 'pro.xlsx')
        ace = self.workbook(result, 'ace.xlsx')
        self.assertEqual(list(pro), ['Sheet1', 'Peptide_quant'])
        self.assertEqual(list(ace), ['Sheet1', 'Peptide_quant'])
        self.assertEqual(pro['Sheet1'][0][:4],
                         ('Protein accession', 'Protein description',
                          'Gene name', 'Unique peptides'))
        self.assertEqual(pro['Sheet1'][1][:-1],
                         ('P2', 'beta [species]', 'gene2', 3,
                          4, 5, 6, 1, 2, 3))
        self.assertEqual(ace['Sheet1'][2][:-1],
                         ('P2', 22, 'K', 'beta [species]', 'gene2',
                          'AK(1)R', 40, 50, 60, 10, 20, 30))
        details = self.details(result)
        self.assertEqual(details, self.details(result, 'ace.xlsx'))
        self.assertEqual(len(details), 1)
        row = details[0]
        self.assertEqual(row['ID'], '7')
        self.assertEqual(row['Peptide ID'], '9')
        self.assertEqual(row['Protein accession'], 'P2')
        self.assertEqual(row['All protein accessions'], 'P1;P2')
        self.assertEqual(row['Gene name (reference)'], 'gene2')
        self.assertEqual(row['Intensity'], 12345.5)
        self.assertEqual(row['Mass error [ppm]'], -1.25)
        self.assertEqual(row['Source row'], 2)
        self.assertEqual(before, {path: hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in paths})

    def test_selected_samples_map_to_canonical_names_and_preserve_original(self):
        rows = [{**self.evidence, 'id': str(index), 'Experiment': sample}
                for index, sample in enumerate(('Con_1', 'SCRaV_1', 'Con_3'))]
        self.write_details(rows)
        mapping = [SampleMap(sample, group) for sample, group in (
            ('Con_1', 'case'), ('Con_2', 'case'), ('Con_3', 'exclude'),
            ('SCRaV_1', 'control'), ('SCRaV_2', 'control'),
            ('SCRaV_3', 'exclude'))]
        result = self.run_import({'mode': 'protein'}, mapping)
        actual = self.details(result)
        self.assertEqual([(r['Source experiment'], r['Experiment']) for r in actual],
                         [('Con_1', 'SCRaV_1'), ('SCRaV_1', 'Con_1')])

    def test_peptide_id_join_uses_ids_not_row_positions_and_preserves_nonunique(self):
        self.write_details(peptides=[
            {'id': '31', 'Sequence': 'OTHER',
             'Unique (Groups)': 'no', 'Unique (Proteins)': 'yes'},
            self.peptide,
        ])
        row = self.details(self.run_import())[0]
        self.assertEqual((row['Unique (Groups)'], row['Unique (Proteins)']),
                         ('yes', 'no'))
        for positive, negative in (('+', '-'), ('true', 'false'), ('1', '0')):
            with self.subTest(positive=positive):
                self.write_details(peptides=[{**self.peptide,
                    'Unique (Groups)': positive, 'Unique (Proteins)': negative}])
                row = self.details(self.run_import())[0]
                self.assertEqual((row['Unique (Groups)'], row['Unique (Proteins)']),
                                 ('yes', 'no'))

    def test_representative_priority_fallback_and_membership_validation(self):
        rows = [self.evidence,
                {**self.evidence, 'id': '8', 'Leading razor protein': ''},
                {**self.evidence, 'id': '9', 'Leading razor protein': '',
                 'Leading proteins': ''}]
        self.write_details(rows)
        self.assertEqual([r['Protein accession'] for r in
                          self.details(self.run_import())], ['P2', 'P1', 'P1'])
        self.write_details([{**self.evidence, 'Leading razor protein': 'P9'}])
        with self.assertRaises(PipelineError):
            self.run_import()

    def test_mixed_decoy_and_contaminant_members_do_not_delete_unflagged_evidence(self):
        self.write_details([{**self.evidence,
                             'Proteins': 'P1;P2;REV__P3;CON__P4'}])
        rows = self.details(self.run_import())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['All protein accessions'],
                         'P1;P2;REV__P3;CON__P4')
        self.assertEqual(rows[0]['Intensity'], 12345.5)

    def test_own_flags_filter_evidence_and_existing_switches_can_disable_them(self):
        self.write_details([self.evidence,
                            {**self.evidence, 'id': '8', 'Reverse': '+'},
                            {**self.evidence, 'id': '9',
                             'Potential contaminant': '+'}])
        self.assertEqual([r['ID'] for r in self.details(self.run_import())], ['7'])
        result = self.run_import({'remove_reverse': 'false',
                                  'remove_contaminants': 'false'})
        self.assertEqual(len(self.details(result)), 3)

    def test_detail_records_are_independent_of_primary_table_thresholds(self):
        self.fixture.write(pro=[self.fixture.pro, {
            **self.fixture.pro, 'id': '11', 'Protein IDs': 'P1',
            'Majority protein IDs': 'P1', 'Unique peptides': '8'}],
            ace=[{**self.fixture.ace, 'Localization prob': '0.01'},
                 {**self.fixture.ace, 'id': '21', 'Protein': 'P1',
                  'Leading proteins': 'P1', 'Position': '11'}])
        self.write_details([self.evidence, {**self.evidence, 'id': '8',
                           'Modifications': 'Unmodified',
                           'Modified sequence': '_AAKR_', 'Acetyl (K)': '0'}])
        result = self.run_import({'min_unique_peptides': '5'})
        self.assertEqual(result.metrics['protein_output'], '1')
        self.assertEqual(result.metrics['acetyl_output'], '1')
        for name in ('pro.xlsx', 'ace.xlsx'):
            rows = self.details(result, name)
            self.assertEqual(len(rows), 2)
            self.assertEqual([r['Protein accession'] for r in rows], ['P2', 'P2'])
            self.assertEqual(rows[1]['Modifications'], 'Unmodified')

    def test_missing_optional_values_stay_empty_and_mass_error_can_be_negative(self):
        blank = {**self.evidence, 'PEP': '', 'Score': '',
                 'Modified sequence': '', 'Intensity': '',
                 'Mass error [ppm]': '-12.5'}
        self.write_details([blank], [{**self.peptide,
                           'Unique (Groups)': '', 'Unique (Proteins)': ''}])
        row = self.details(self.run_import())[0]
        for key in ('PEP', 'Score', 'Modified sequence', 'Intensity',
                    'Unique (Groups)', 'Unique (Proteins)'):
            self.assertIsNone(row[key], key)
        self.assertEqual(row['Mass error [ppm]'], -12.5)

    def test_decoy_only_schema_filters_empty_candidate_record_before_validation(self):
        header = ['Decoy' if key == 'Reverse' else key for key in EVIDENCE_HEADER]
        decoy = {**self.evidence, 'id': '8', 'Decoy': '+', 'Proteins': '',
                 'Leading razor protein': '', 'Leading proteins': 'REV__P2'}
        self.write_details([self.evidence, decoy], evidence_header=header)
        paths = [self.txt / name for name in ('evidence.txt', 'peptides.txt')]
        before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
        result = self.run_import()
        for name in ('pro.xlsx', 'ace.xlsx'):
            rows = self.details(result, name)
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['ID'], rows[0]['Intensity']), ('7', 12345.5))
        self.assertEqual(result.metrics['peptide_excluded_reverse'], '1')
        self.assertEqual(result.metrics['peptide_excluded_flag'], '1')
        self.assertEqual(before, {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths})

    def test_both_decoy_columns_are_honored_and_row_is_counted_once(self):
        header = (*EVIDENCE_HEADER, 'Decoy')
        rows = [self.evidence,
                {**self.evidence, 'id': '8', 'Reverse': '', 'Decoy': '+'},
                {**self.evidence, 'id': '9', 'Reverse': '+', 'Decoy': ''},
                {**self.evidence, 'id': '10', 'Reverse': '+', 'Decoy': '+'}]
        self.write_details(rows, evidence_header=header)
        result = self.run_import()
        self.assertEqual(len(self.details(result)), 1)
        self.assertEqual(result.metrics['peptide_excluded_reverse'], '3')
        self.assertEqual(result.metrics['peptide_excluded_flag'], '3')
        retained = self.run_import({'remove_reverse': 'false'})
        self.assertEqual([row['ID'] for row in self.details(retained)], ['7', '8', '9', '10'])

    def test_empty_candidates_still_fail_when_not_excluded_as_decoy(self):
        header = ['Decoy' if key == 'Reverse' else key for key in EVIDENCE_HEADER]
        missing = {**self.evidence, 'Proteins': ''}
        self.write_details([missing], evidence_header=header)
        with self.assertRaisesRegex(PipelineError, '代表蛋白不在 Proteins'):
            self.run_import()
        self.write_details([{**missing, 'Decoy': '+'}], evidence_header=header)
        with self.assertRaisesRegex(PipelineError, '代表蛋白不在 Proteins'):
            self.run_import({'remove_reverse': 'false'})

    def test_match_blanks_are_explained_in_both_files_without_fabricated_sequence(self):
        import json
        rows = [{**self.evidence, 'id': str(i), 'Type': kind,
                 'Modified sequence': '', 'PEP': 'NaN', 'Score': 'NaN'}
                for i, kind in enumerate(('TIMS-MULTI-MATCH', 'MULTI-MATCH', 'MATCH'))]
        self.write_details(rows)
        result = self.run_import()
        for name in ('pro.xlsx', 'ace.xlsx'):
            for row, source in zip(self.details(result, name), rows):
                self.assertIsNone(row['Modified sequence'])
                self.assertEqual(row['Modifications'], 'Acetyl (K)')
                self.assertEqual(row['Type'], source['Type'])
                self.assertEqual(row['鉴定方式'], '匹配转移（MATCH）')
                self.assertIn('空白不代表未修饰', row['修饰序列空缺原因'])
                self.assertEqual(row['Intensity'], 12345.5)
        data = json.loads((result.run_dir / 'import-settings.json').read_text(encoding='utf-8'))
        self.assertEqual(data['peptide_details']['schema_version'], 2)
        self.assertEqual(data['peptide_details']['counts']['missing_modified_sequence_match'], 3)
        self.assertIn('其中MATCH：3条', result.log)

    def test_direct_identifications_distinguish_present_sequence_and_source_blank(self):
        rows = [{**self.evidence, 'id': str(i), 'Type': kind,
                 'Modified sequence': '' if i % 2 else '_AAK(ac)R_'}
                for i, kind in enumerate(('TIMS-MULTI-MSMS', 'ISO-MSMS', 'MSMS',
                                           'MULTI-SECPEP', 'TIMS-MULTI-SECPEP'))]
        self.write_details(rows)
        for row, source in zip(self.details(self.run_import()), rows):
            self.assertEqual(row['鉴定方式'], 'MS/MS直接鉴定')
            self.assertEqual(row['Modified sequence'], source['Modified sequence'] or None)
            if source['Modified sequence']:
                self.assertIsNone(row['修饰序列空缺原因'])
            else:
                self.assertIn('回查原始结果', row['修饰序列空缺原因'])

    def test_unknown_type_is_preserved_and_never_guessed_from_modifications(self):
        rows = [{**self.evidence, 'id': str(i), 'Type': kind, 'Modified sequence': ''}
                for i, kind in enumerate(('FUTURE-TYPE', '', 'MSMS-MATCH-UNKNOWN'))]
        self.write_details(rows)
        for row, source in zip(self.details(self.run_import()), rows):
            self.assertEqual(row['Type'], source['Type'] or None)
            self.assertIn('未明确', row['修饰序列空缺原因'])
            self.assertIsNone(row['Modified sequence'])
        self.write_details([{**self.evidence, 'Type': 'MATCH', 'Modified sequence': '_AAK(ac)R_'}])
        row = self.details(self.run_import())[0]
        self.assertEqual(row['Modified sequence'], '_AAK(ac)R_')
        self.assertIsNone(row['修饰序列空缺原因'])

    def test_missing_source_columns_have_explicit_reasons_without_changing_first_part(self):
        self.write_details(evidence_header=[h for h in EVIDENCE_HEADER if h not in ('Type', 'Modified sequence')])
        result = self.run_import()
        for name in ('pro.xlsx', 'ace.xlsx'):
            row = self.details(result, name)[0]
            self.assertIsNone(row['Type'])
            self.assertEqual(row['鉴定方式'], '源表未提供鉴定类型')
            self.assertIn('缺少 Modified sequence 列', row['修饰序列空缺原因'])
            self.assertIsNone(row['Modified sequence'])
        self.assertEqual(result.metrics['peptide_missing_modified_sequence_column'], '1')

    def test_whitespace_blank_and_unmodified_match_keep_source_values(self):
        self.write_details([{**self.evidence, 'Type': 'TIMS-MULTI-MATCH',
                             'Modifications': 'Unmodified', 'Modified sequence': '  '}])
        row = self.details(self.run_import())[0]
        self.assertEqual(row['Modified sequence'], '  ')
        self.assertEqual(row['Modifications'], 'Unmodified')
        self.assertIn('匹配转移', row['修饰序列空缺原因'])

    def test_nan_missing_quality_scores_stay_blank_without_hiding_invalid_intensity(self):
        self.write_details([
            {**self.evidence, 'PEP': 'NaN', 'Score': 'NaN',
             'Mass error [ppm]': 'NaN'},
            {**self.evidence, 'id': '8', 'PEP': 'NaN', 'Score': 'NaN',
             'Mass error [ppm]': '-3.25'},
        ])
        result = self.run_import()
        for name in ('pro.xlsx', 'ace.xlsx'):
            rows = self.details(result, name)
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertIsNone(row['PEP'])
                self.assertIsNone(row['Score'])
                self.assertEqual(row['Intensity'], 12345.5)
            self.assertIsNone(rows[0]['Mass error [ppm]'])
            self.assertEqual(rows[1]['Mass error [ppm]'], -3.25)
        self.write_details([{**self.evidence, 'Intensity': 'NaN'}])
        with self.assertRaises(PipelineError):
            self.run_import()
    def test_bad_numeric_values_are_rejected_instead_of_silently_zeroed(self):
        for field, invalid in (('Intensity', '-1'), ('Intensity', 'nan'),
                               ('Score', 'bad'), ('PEP', '1.01'),
                               ('PEP', '-0.1'), ('PEP', 'inf'),
                               ('Charge', '1.5'), ('m/z', '0'),
                               ('Mass error [ppm]', 'inf')):
            with self.subTest(field=field, invalid=invalid):
                self.write_details([{**self.evidence, field: invalid}])
                with self.assertRaises(PipelineError):
                    self.run_import()
        self.assertTrue(all(t['status'] != 'complete'
                            for t in self.library.list_tasks()))

    def test_missing_evidence_exports_empty_second_part_and_explains_limitation(self):
        (self.txt / 'evidence.txt').unlink()
        result = self.run_import()
        self.assertEqual(self.details(result), [])
        self.assertEqual(self.details(result, 'ace.xlsx'), [])
        self.assertIn('evidence.txt', result.log)

    def test_missing_peptide_table_keeps_evidence_and_blank_unique_flags(self):
        (self.txt / 'peptides.txt').unlink()
        result = self.run_import()
        row = self.details(result)[0]
        self.assertIsNone(row['Unique (Groups)'])
        self.assertIsNone(row['Unique (Proteins)'])
        self.assertIn('peptides.txt', result.log)

    def test_present_files_with_incomplete_schema_fail(self):
        for missing in ('Sequence', 'Experiment', 'Intensity', 'Peptide ID'):
            with self.subTest(file='evidence', missing=missing):
                self.write_details(evidence_header=[h for h in EVIDENCE_HEADER
                                                    if h != missing])
                with self.assertRaises(PipelineError):
                    self.run_import()
        for missing in PEPTIDE_HEADER:
            with self.subTest(file='peptides', missing=missing):
                self.write_details(peptide_header=[h for h in PEPTIDE_HEADER
                                                   if h != missing])
                with self.assertRaises(PipelineError):
                    self.run_import()

    def test_duplicate_or_conflicting_peptide_links_are_rejected(self):
        for peptides in ([self.peptide, self.peptide],
                         [{**self.peptide, 'Sequence': 'WRONG'}],
                         [{**self.peptide, 'Unique (Groups)': 'unknown'}]):
            with self.subTest(peptides=peptides):
                self.write_details(peptides=peptides)
                with self.assertRaises(PipelineError):
                    self.run_import()

    def test_database_and_modified_sequence_text_never_become_excel_formulas(self):
        self.write_details([{**self.evidence, 'Modified sequence': '=1+1',
                             'Raw file': '=2+2', 'Type': '=5+5'}])
        fixtures.write_tsv(self.fixture.reference,
                           ['# feature', 'product_accession', 'symbol'],
                           [{'# feature': 'CDS', 'product_accession': 'P2',
                             'symbol': '=3+3'}])
        result = self.run_import()
        book = load_workbook(result.run_dir / 'pro.xlsx', data_only=False)
        try:
            sheet = book['Peptide_quant']
            columns = {cell.value: cell.column for cell in sheet[1]}
            for title, value in (('Modified sequence', '=1+1'),
                                 ('Raw file', '=2+2'), ('Gene name (reference)', '=3+3'), ('Type', '=5+5')):
                cell = sheet.cell(2, columns[title])
                self.assertEqual(cell.value, value)
                self.assertEqual(cell.data_type, 's')
        finally:
            book.close()

    def test_sheet_row_limit_splits_details_without_loss_or_duplicate_intensity(self):
        self.write_details([{**self.evidence, 'id': str(i), 'Intensity': str(i + 1)}
                            for i in range(5)])
        with patch('app.maxquant_peptides.MAX_DATA_ROWS', 2):
            result = self.run_import()
        for name in ('pro.xlsx', 'ace.xlsx'):
            sheets = self.workbook(result, name)
            details = [values for title, values in sheets.items()
                       if title.startswith('Peptide_quant')]
            self.assertEqual([len(values) - 1 for values in details], [2, 2, 1])
            rows = self.details(result, name)
            self.assertEqual([r['ID'] for r in rows], ['0', '1', '2', '3', '4'])
            self.assertEqual(sum(r['Intensity'] for r in rows), 15)

    def test_cancellation_during_detail_export_does_not_publish_a_complete_result(self):
        self.write_details([{**self.evidence, 'id': str(i)} for i in range(200)])
        event = threading.Event()
        checks = 0
        def cancel_during_work():
            nonlocal checks
            checks += 1
            return checks > 50
        with self.library.execution_scope(project='Q', dataset='joint', title='cancel'):
            with patch.object(event, 'is_set', side_effect=cancel_during_work):
                with self.assertRaises(PipelineError):
                    from app.maxquant_import import run_maxquant_import
                    run_maxquant_import(str(self.txt), cancel_event=event)
        self.assertGreater(checks, 50)
        self.assertTrue(all(t['status'] != 'complete'
                            for t in self.library.list_tasks()))


if __name__ == '__main__':
    unittest.main()
