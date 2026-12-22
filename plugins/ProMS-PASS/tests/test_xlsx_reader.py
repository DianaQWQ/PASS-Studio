"""A large unused detail sheet must not be scanned to open the main input."""
from collections import Counter
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
import csv
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook as standard_load_workbook
from openpyxl.worksheet._reader import WorkSheetParser
from app.xlsx_reader import load_workbook
from app.input_import import workbook_preview
from app.preflight import check_protein
from app.proteomics import CONFIG_DIR, read_settings


class _TrackedStream:
    def __init__(self, stream, counts, name):
        self.stream, self.counts, self.name = stream, counts, name
    def read(self, *args, **kwargs):
        result = self.stream.read(*args, **kwargs)
        self.counts[self.name] += len(result)
        return result
    def __getattr__(self, name):
        return getattr(self.stream, name)
    def __enter__(self):
        return self
    def __exit__(self, *args):
        self.stream.close()


@contextmanager
def tracked_zip_reads():
    counts = Counter()
    original = ZipFile.open
    def tracked(archive, name, mode='r', *args, **kwargs):
        result = original(archive, name, mode, *args, **kwargs)
        if mode != 'r':
            return result
        key = name if isinstance(name, str) else name.filename
        return _TrackedStream(result, counts, key)
    with patch.object(ZipFile, 'open', tracked):
        yield counts


class XlsxReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def source(self):
        path = self.root / 'streamed.xlsx'
        book = Workbook(write_only=True)
        main = book.create_sheet('Sheet1')
        main.append(['Protein accession', 'Protein description', 'Gene name', 'Unique peptides'] +
                    ['LFQ intensity ' + group + '_' + str(i) for group in ('SCRaV', 'Con') for i in (1, 2, 3)])
        main.append(['P1', 'protein', 'gene1', 2, 1, 2, 3, 4, 5, 6])
        detail = book.create_sheet('Peptide_quant')
        detail.append(['field_' + str(i) for i in range(31)])
        for i in range(100):
            detail.append([f'{i}_{j}_' + 'A' * 100 for j in range(31)])
        book.save(path)
        return path

    def test_opening_dimensionless_details_reads_headers_instead_of_all_cells(self):
        path = self.source()
        with ZipFile(path) as archive:
            size = archive.getinfo('xl/worksheets/sheet2.xml').file_size
            self.assertGreater(size, 300000)
            self.assertNotIn(b'<dimension', archive.read('xl/worksheets/sheet2.xml'))
        with tracked_zip_reads() as baseline:
            original = standard_load_workbook(path, read_only=True, data_only=True)
            original.close()
        self.assertGreaterEqual(baseline['xl/worksheets/sheet2.xml'], size)
        with tracked_zip_reads() as actual:
            book = load_workbook(path, read_only=True, data_only=True)
            self.assertEqual(book.sheetnames, ['Sheet1', 'Peptide_quant'])
            self.assertLessEqual(actual['xl/worksheets/sheet2.xml'], 32768)
            self.assertIsNone(book['Peptide_quant'].max_row)
            self.assertEqual(list(book['Sheet1'].values)[1], ('P1', 'protein', 'gene1', 2, 1, 2, 3, 4, 5, 6))
            self.assertEqual(len(list(book['Peptide_quant'].values)), 101)
            book.close()

    def test_existing_dimensions_and_formula_modes_match_standard_reader(self):
        path = self.root / 'standard.xlsx'
        book = Workbook()
        sheet = book.active
        sheet.title = 'Quant'
        sheet.append(['value', 'formula'])
        sheet.append([3.5, '=A2*2'])
        book.create_sheet('Hidden').sheet_state = 'hidden'
        book.save(path)
        for data_only in (False, True):
            with self.subTest(data_only=data_only):
                original = standard_load_workbook(path, read_only=True, data_only=data_only)
                actual = load_workbook(path, read_only=True, data_only=data_only)
                try:
                    self.assertEqual(actual.sheetnames, original.sheetnames)
                    self.assertEqual(actual['Hidden'].sheet_state, 'hidden')
                    self.assertEqual(actual['Quant'].calculate_dimension(), 'A1:B2')
                    self.assertEqual(list(actual['Quant'].values), list(original['Quant'].values))
                finally:
                    actual.close(); original.close()

    def test_sparse_dimensionless_rows_are_not_truncated(self):
        path = self.root / 'sparse.xlsx'
        book = Workbook(write_only=True)
        sheet = book.create_sheet('Sparse')
        sheet.append([1, None, 3])
        sheet.append([None, 4])
        sheet.append([None, None, None, None, 5])
        book.save(path)
        original = standard_load_workbook(path, read_only=True)
        actual = load_workbook(path, read_only=True)
        try:
            self.assertEqual(list(actual['Sparse'].values), list(original['Sparse'].values))
            self.assertEqual(list(actual['Sparse'].values)[2][-1], 5)
        finally:
            actual.close(); original.close()

    def test_preflight_reads_only_primary_table_with_large_details_attached(self):
        path = self.source()
        design = self.root / 'design.csv'
        with design.open('w', newline='', encoding='utf-8') as stream:
            writer = csv.writer(stream)
            writer.writerow(['column', 'group'])
            writer.writerows(('LFQ intensity ' + group + '_' + str(i), group) for group in ('SCRaV', 'Con') for i in (1, 2, 3))
        with tracked_zip_reads() as reads:
            report = check_protein(path, design, read_settings(CONFIG_DIR / 'analysis-defaults.csv'))
        self.assertTrue(report.ok, report.text())
        self.assertEqual(report.metrics['rows'], 1)
        self.assertLessEqual(reads['xl/worksheets/sheet2.xml'], 4 * 32768)
        self.assertEqual(workbook_preview(str(path))['sheet'], 'Sheet1')

    def test_non_read_only_loading_and_binary_streams_remain_supported(self):
        path = self.source()
        book = load_workbook(BytesIO(path.read_bytes()), read_only=True)
        self.assertEqual(book.sheetnames, ['Sheet1', 'Peptide_quant'])
        book.close()
        editable = load_workbook(path)
        editable['Sheet1']['A2'] = 'P2'
        self.assertEqual(editable['Sheet1']['A2'].value, 'P2')
        editable.close()

    def _consumer_source(self, header, rows):
        path = self.root / ('consumer_' + str(len(list(self.root.iterdir()))) + '.xlsx')
        book = Workbook(write_only=True)
        main = book.create_sheet('Sheet1')
        main.append(header)
        for row in rows:
            main.append(row)
        detail = book.create_sheet('Peptide_quant')
        detail.append(['field_' + str(i) for i in range(31)])
        for i in range(100):
            detail.append([f'{i}_{j}_' + 'A' * 100 for j in range(31)])
        book.save(path)
        return path

    def test_plot_and_david_consumers_do_not_scan_unused_detail_rows(self):
        from app import david_inputs, graph_custom_volcano, pca_compute, pearson_compute, rsd_compute
        path = self._consumer_source(
            ['Protein accession', 'Gene name', 'FC', 'P-value', 'sample1', 'sample2'],
            [['XP_12345.1', 'GENE1', 2, .01, 1, 2]],
        )
        required = ['Protein accession', 'Gene name', 'sample1', 'sample2']
        readers = {
            'custom_volcano': lambda: graph_custom_volcano.read_custom_volcano(path, 'protein'),
            'pca': lambda: pca_compute._load_abundances(path, 'Sheet1', ['sample1', 'sample2'], required, 'Protein accession'),
            'pearson': lambda: pearson_compute._read_matrix(path, 'Sheet1', ['sample1', 'sample2'], required, 'Protein accession'),
            'rsd': lambda: rsd_compute._read_matrix(path, 'Sheet1', ['sample1', 'sample2'], required, 'Protein accession'),
        }
        for name, read in readers.items():
            with self.subTest(consumer=name), tracked_zip_reads() as reads:
                result = read()
                if name == 'custom_volcano':
                    self.assertEqual(result['data'][0]['fc'], 2)
                else:
                    matrix = result if name == 'pearson' else result[0]
                    self.assertEqual(matrix.tolist(), [[1, 2]])
                self.assertLessEqual(reads['xl/worksheets/sheet2.xml'], 32768)
        single_column = self._consumer_source(['REFSEQ_PROTEIN'], [['XP_12345.1']])
        with tracked_zip_reads() as reads:
            _, ids = david_inputs.file_values(single_column)
        self.assertEqual(ids, ('XP_12345.1',))
        self.assertLessEqual(reads['xl/worksheets/sheet2.xml'], 32768)

    def test_david_chart_reader_skips_unrelated_detail_sheets_without_truncating_chart(self):
        from app.enrichment import read_david
        headers = ['Category', 'Term', 'Count', 'P-Value', 'Benjamini', 'Fold Enrichment']
        records = [['GOTERM_BP_DIRECT', f'GO:{i:07d}~term {i}', 3, .01, .02, 2]
                   for i in range(1, 31)]
        path = self._consumer_source(headers, records)
        with ZipFile(path) as archive:
            detail_size = archive.getinfo('xl/worksheets/sheet2.xml').file_size
        with tracked_zip_reads() as reads:
            actual, files = read_david(path, 'go', dataset='protein', direction='Up',
                                      species='Danio rerio', background='DAVID default')
        self.assertEqual(len(actual), 30)
        self.assertEqual(actual[-1]['term_id'], 'GO:0000030')
        self.assertEqual(actual[-1]['source_row'], '31')
        self.assertEqual(files, [path])
        self.assertLess(reads['xl/worksheets/sheet2.xml'], detail_size / 2)

    def test_matrix_consumers_treat_omitted_trailing_cells_as_missing(self):
        from app import pca_compute, pearson_compute, rsd_compute
        import numpy as np
        columns = ['sample1', 'sample2', 'sample3']
        required = ['Protein accession', 'Gene name'] + columns
        path = self._consumer_source(required,
            [['P1', 'gene1', 1, 2, None], ['P2', None, None, None, None]])
        readers = {
            'pca': pca_compute._load_abundances,
            'pearson': pearson_compute._read_matrix,
            'rsd': rsd_compute._read_matrix,
        }
        for name, reader in readers.items():
            with self.subTest(consumer=name):
                result = reader(path, 'Sheet1', columns, required, 'Protein accession')
                matrix = result if name == 'pearson' else result[0]
                self.assertEqual(matrix.shape, (2, 3))
                self.assertEqual(matrix[0, :2].tolist(), [1, 2])
                self.assertTrue(np.isnan(matrix[0, 2]))
                self.assertTrue(np.isnan(matrix[1]).all())
                if name == 'rsd':
                    self.assertEqual(result[2], ['gene1', 'P2'])

    def test_library_global_dimension_parser_is_never_patched(self):
        path = self.source()
        method = WorkSheetParser.parse_dimensions
        book = load_workbook(path, read_only=True)
        try:
            self.assertIs(WorkSheetParser.parse_dimensions, method)
        finally:
            book.close()


if __name__ == '__main__':
    unittest.main()
