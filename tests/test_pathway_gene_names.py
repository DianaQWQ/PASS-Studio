import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from openpyxl import Workbook, load_workbook
from app.pathway_gene_names import member_mapping, member_names, write_chart_workbook, COLUMN
from app.david_analysis import CHART_FIELDS
from app.proteomics import RunResult


class MemberNamesTests(unittest.TestCase):
    def test_order_versions_duplicates_missing_conflicts(self):
        names = member_names('XP_1.2, XP_2, XP_1.2;XP_3|XP_4',
                             {'XP_1': {'abc'}, 'XP_2': {'a', 'b'}, 'XP_4': {'xyz'}}, {'XP_4'}, 'REFSEQ_PROTEIN')
        self.assertEqual(names, 'abc; [冲突:XP_2]; abc; [未匹配:XP_3]; [冲突:XP_4]')

    def test_source_mapping_and_wrong_species(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); source = root/'source.xlsx'
            book = Workbook(); sheet = book.active; sheet.title = 'All'
            sheet.append(['Protein accession', 'Gene name', 'Protein description'])
            for row in [('XP_1.1','good','protein [Danio rerio]'),('XP_2','bad','protein [Mus musculus]'),
                        ('XP_3','XP_3',''),('XP_4','a;b',''),('XP_5.1','one',''),('XP_5.2','two','')]:
                sheet.append(row)
            book.save(source)
            result = RunResult(root, {}, {}, '')
            with patch('app.david_analysis._source', return_value=(result, source, 'All')), patch('app.analysis_data.table_for', return_value=(source,'All')):
                mapping, ambiguous = member_mapping(root, 'protein', 'Danio rerio', 'REFSEQ_PROTEIN')
            self.assertEqual(mapping['XP_1'], {'good'})
            self.assertNotIn('XP_2', mapping); self.assertNotIn('XP_3', mapping)
            self.assertIn('XP_4', ambiguous); self.assertEqual(mapping['XP_5'], {'one','two'})

    def test_same_species_reference_only(self):
        with patch('app.david_analysis._source', side_effect=KeyError()):
            mapping, _ = member_mapping('', 'protein', 'Siniperca chuatsi', 'REFSEQ_PROTEIN')
            other, _ = member_mapping('', 'protein', 'Danio rerio', 'REFSEQ_PROTEIN')
        self.assertGreater(len(mapping), 10000); self.assertEqual(other, {})

    def test_excel_only_one_column_and_original_cells_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)/'result.xlsx'
            row = {key: '' for key in CHART_FIELDS}
            row.update(Category='KEGG_PATHWAY', Term='test', Count='2', Benjamini='0.3', **{'User Ids':'XP_1, XP_2'})
            tables = {'up':[row], 'down':[]}
            before = json.dumps(tables)
            with patch('app.pathway_gene_names.member_mapping', return_value=({'XP_1':{'abc'}},set())):
                write_chart_workbook(target, tables, '', 'protein', 'Danio rerio', 'REFSEQ_PROTEIN')
            self.assertEqual(before, json.dumps(tables))
            book = load_workbook(target)
            self.assertEqual(book.sheetnames, ['Up','Down'])
            self.assertEqual(tuple(c.value for c in book['Up'][1]), (*CHART_FIELDS, COLUMN))
            self.assertEqual(book['Up']['O2'].value, 'abc; [未匹配:XP_2]')
            self.assertEqual(book['Up']['N2'].value, 'XP_1, XP_2')
            self.assertEqual(book['Up']['C2'].value, 2)
            self.assertEqual(book['Up']['H2'].value, .3)
            self.assertEqual(book['Down'].max_row, 1)
            book.close()
