import csv
from pathlib import Path
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from openpyxl import load_workbook
import test_david_pair as fixtures
from app import david_analysis as d
from app.david_pair import _workbook
from app.pathway_gene_names import COLUMN


class DirectionExportTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.PairedDavidTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def factory(self, empty=False):
        clients, create = self.fixture.factory()
        def factory():
            client = create()
            original = client.call
            def call(method, *args):
                root, raw = original(method, *args)
                if method == 'getChartReport':
                    for node in list(root.iter()):
                        if node.tag.rsplit('}', 1)[-1] == 'return':
                            if empty:
                                node.clear()
                            else:
                                ET.SubElement(node, 'geneIds').text = 'XP_2, XP_1, XP_2, XP_999999999'
                    raw = ET.tostring(root)
                return root, raw
            client.call = call
            return client
        return factory

    def test_all_three_modes_export_names_preserve_csv_statistics(self):
        original = (self.fixture.source / 'pro_DE.xlsx').read_bytes()
        for mode in ('up', 'down', 'both'):
            with self.subTest(mode=mode), patch.object(d, 'DavidSOAPClient', side_effect=self.factory()):
                result = d.run_david_analysis(self.fixture.source, 'protein', mode, 'Siniperca chuatsi',
                                              'test@example.invalid', id_type='REFSEQ_PROTEIN')
                self.assertEqual(result.metrics['status'], 'complete')
                key = '上下调富集结果 Excel' if mode == 'both' else '富集结果 Excel'
                book = load_workbook(result.files[key], read_only=True, data_only=True)
                directions = ('up','down') if mode == 'both' else (mode,)
                self.assertEqual(book.sheetnames, [x.title() for x in directions])
                for direction in directions:
                    folder = Path(result.metrics[direction+'_result_dir']) if mode == 'both' else result.run_dir
                    records = []
                    for kind in ('go', 'kegg'):
                        with (folder/(kind+'_chart.csv')).open(encoding='utf-8-sig',newline='') as f:
                            records.extend(csv.DictReader(f))
                    baseline = folder/'baseline-test.xlsx'
                    _workbook(baseline, d.CHART_FIELDS, {direction: records}, directions=(direction,))
                    old = load_workbook(baseline, read_only=True, data_only=True)
                    rows = list(book[direction.title()].values)
                    self.assertEqual(rows[0], (*d.CHART_FIELDS, COLUMN))
                    self.assertEqual([r[:-1] for r in rows], list(old[direction.title()].values))
                    self.assertEqual(len(rows), 3)  # one GO and one KEGG
                    for row in rows[1:]:
                        self.assertEqual(row[-1], 'gene2; gene1; gene2; [未匹配:XP_999999999]')
                    old.close()
                book.close()
        self.assertEqual(original, (self.fixture.source/'pro_DE.xlsx').read_bytes())

    def test_empty_single_direction_still_exports_header(self):
        for direction in ('up','down'):
            with self.subTest(direction=direction), patch.object(d, 'DavidSOAPClient', side_effect=self.factory(empty=True)):
                result = d.run_david_analysis(self.fixture.source, 'protein', direction, 'Siniperca chuatsi',
                                              'test@example.invalid', id_type='REFSEQ_PROTEIN')
                self.assertEqual(result.metrics['status'],'complete')
                book = load_workbook(result.files['富集结果 Excel'], read_only=True, data_only=True)
                self.assertEqual(book.sheetnames,[direction.title()])
                self.assertEqual(list(book[direction.title()].values), [(*d.CHART_FIELDS,COLUMN)])
                book.close()
